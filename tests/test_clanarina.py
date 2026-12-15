"""/moja-clanarina (18.10.2026): a member's plans, the plans to add, and the
ledger, on one page (Shape Club's billing page in QMT's look). It took over
/cjenik's price list (the old address leads here) and /profil's članarina
and payment history; the links that led to either now lead here. The Stripe
states (a card subscription, its tier switch, the portal) are in
tests/test_payments.py, which fakes Stripe.

The online plan's tiers (20.10.2026: Membership.tier, QMove START / PRO /
ELITE, the landing's three cards) are here too, on every page they show
on: their migration, the uplata that records one on /clanarine and its
forms, the landing's one owned card and the Paket fact here. The browser
half of /clanarine's form is in tests/test_copy.py, beside its walk.

Since 29.11.2026 /clanarine's own rules are here too (the end of the
file): "Poništi zadnju uplatu" (the ledger's void uplata, Payment.before),
the confirm before an uplata is recorded, the reads that stay the same for
5 members as for 50, the search, and the page in a browser on a phone and
a desktop. Since 30.11.2026 "Produlji" too (a plan extended by some days,
PlanExtension), its undo in one order with the uplata's, and that day's
migration (c4e8b1d7a290)."""

from __future__ import annotations

import importlib.util
import json
import os
import pathlib
import re
import threading
import time
from datetime import date, datetime, timedelta
from html import unescape
from urllib.parse import unquote

os.environ["DATABASE_URL"] = "postgresql+psycopg:///qmt_test"
os.environ["ALLOWED_EMAILS"] = "ivan@test.local,ana@test.local,sara@test.local"
os.environ["OWNER_EMAIL"] = "trener@test.local"

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi.testclient import TestClient
from sqlalchemy import inspect as sa_inspect, select, text as sa_text

from qmt import auth, config, copy, db, payments
from qmt.models import (PLAN_TYPES, Base, Booking, Membership, Payment, PlanExtension, SessionTemplate, SiteCopy,
                        TrainingSession, User, add_month, sub_month)
from qmt.web.app import app


@pytest.fixture(autouse=True)
def clean_db():
    Base.metadata.drop_all(db.engine)
    Base.metadata.create_all(db.engine)
    yield


def make_user(email: str, is_trainer: bool = False, plans: tuple[str, ...] = ()) -> int:
    u = db.create_user(email, email.split("@")[0], auth.hash_password("lozinka123"))
    db.mark_email_verified(email)
    db.update_profile(u.id, email.split("@")[0], "Test", date(1990, 1, 1), "")
    if is_trainer:
        with db.session_scope() as s:
            s.get(User, u.id).is_trainer = True
            s.get(User, u.id).is_admin = True      # the trainer here is Amir, an admin since 15.12.2026 (tests/test_uloge.py)
    for plan in plans:
        db.record_payment(u.id, plan)
    return u.id


def client_for(email: str) -> TestClient:
    c = TestClient(app)
    r = c.post("/login", data={"email": email, "password": "lozinka123"}, follow_redirects=False)
    assert r.status_code == 303, "login failed"
    return c


def set_membership(uid: int, plan: str, **fields) -> Membership:
    """Move a membership's dates (or tier) to the state a test needs."""
    with db.session_scope() as s:
        m = s.scalar(select(Membership).where(Membership.user_id == uid, Membership.plan == plan))
        for k, v in fields.items():
            setattr(m, k, v)
        s.flush()
        s.expunge(m)
        return m


def _tag_start(page: str, mark: str, start: int = 0) -> int:
    """Where the tag holding `mark` opens (its "<"), searching from `start`;
    -1 when there is none."""
    i = page.find(mark, start)
    return -1 if i < 0 else page.rindex("<", 0, i)


def _until_next(page: str, start: int, *marks: str) -> str:
    """page[start:] up to the first tag holding one of `marks`, or </main>."""
    ends = [_tag_start(page, m, page.index(">", start)) for m in marks] + [page.find("</main>", start)]
    return page[start:min(i for i in ends if i > start)]


def section(page: str, heading_id: str) -> str:
    """One section of the page, by its heading's id, up to the next one (the
    plans' has no heading since 7.12.2026: its own id)."""
    marker = f'aria-labelledby="{heading_id}"'
    return _until_next(page, _tag_start(page, marker if marker in page else f'id="{heading_id}"'), 'class="mc-sec"')


def card(page: str, key: str) -> str:
    """The plan's own card, up to the next card or section."""
    return _until_next(page, _tag_start(page, f'id="plan-{key}"'), 'id="plan-', 'class="mc-sec"')


def text(html: str) -> str:
    """What a reader sees: tags dropped, whitespace collapsed."""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


D = "%-d.%-m.%Y."


# ---------- who gets the page ----------

def test_members_only_and_the_trainer_has_his_own_page():
    make_user("ivan@test.local", plans=("grupni",))
    make_user("trener@test.local", is_trainer=True)
    guest, ivan, trener = TestClient(app), client_for("ivan@test.local"), client_for("trener@test.local")

    r = guest.get("/moja-clanarina", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login?next=/moja-clanarina"
    r = trener.get("/moja-clanarina")                                # the trainer and the owner see it too:
    assert r.status_code == 200 and 'data-copy="clanarina.h.bills"' in r.text   # where the page's texts are edited
    assert r.text.count("Nemaš aktivnu članarinu") == 1              # no membership talk for them: only the
    assert r.text.index("Ovo vidi član bez članarine:") < r.text.index("Nemaš aktivnu članarinu")   # preview
    r = ivan.get("/moja-clanarina")
    assert r.status_code == 200 and '<h1><span class="t">Moja članarina</span></h1>' in r.text
    assert "<title>Moja članarina — QMT</title>" in r.text
    # the plans he does not hold are Cjenik's (the night of 30.11.2026)
    assert 'id="plan-grupni"' in r.text and 'id="plan-individualni"' not in r.text and "Dodaj plan" not in r.text
    # /cjenik, its old address for a while (18.10. to 30.11.2026), is a page
    # again, old links in emails lead to it, and a flash shows on it
    for c in (ivan, guest, trener):
        page = c.get("/cjenik?error=Nešto", follow_redirects=False)
        assert page.status_code == 200 and "Nešto" in page.text and 'id="plan-individualni"' in page.text


# ---------- a cash member's page ----------

def test_cash_member_sees_a_card_per_plan_the_plans_to_add_and_the_ledger():
    uid = make_user("ivan@test.local", plans=("online", "grupni", "individualni"))
    # a tiered grupni with one termin booked in this cycle
    set_membership(uid, "grupni", sessions_per_cycle=12)
    sid = db.add_oneoff_session("Grupni trening", datetime.now(config.TZ) + timedelta(days=1), 60, 8, None)
    db.book(uid, sid)
    # the ledger: an older uplata, then today's three (newest first)
    with db.session_scope() as s:
        s.add(Payment(user_id=uid, plan="grupni", method="kartica", paid_on=date(2026, 8, 3)))
    m = {x.plan: x for x in db.memberships_for(uid)}

    page = client_for("ivan@test.local").get("/moja-clanarina").text
    mine = section(page, "mcPlans")
    # no heading over the cards since 7.12.2026 (the owner: "remove "Tvoji planovi" completely")
    assert "Tvoji planovi" not in page and '<section class="mc-sec" id="mcPlans" aria-label="Planovi">' in page
    assert mine.count("<h2") == len(re.findall(r'class="card plan-card ', mine)) and "<h3" not in mine   # each card's name the next heading
    # one card per plan, in PLAN_TYPES order, each saying it is active
    ids = re.findall(r'<section class="card plan-card is-active" id="plan-(\w+)"', mine)
    assert ids == ["grupni", "individualni", "online"]
    assert mine.count('<span class="chip ok"><span class="t">aktivna</span></span>') == 3
    for key in ids:
        c = text(card(page, key))
        assert c.startswith("Paket"), c[:40]
        x = m[key]
        # the member's words for the three dates (15.12.2026): "vrijedi do" Kraj, the last day to pay "najkasnije do"
        assert f"Uplaćeno {x.paid_on:{D}}" in c and f"Sljedeća uplata najkasnije do {x.dospijece:{D}}" in c
        assert f"Vrijedi do {x.next_payment:{D}}" in c
        # where and by when to pay, in one sentence (how, nowhere: 30.11.2026)
        assert (f"Članarina vrijedi do {x.next_payment:{D}} Sljedeću uplatu obavi najkasnije do "
                f"{x.dospijece:{D}} — na račun.") in c
        assert "/placanje" not in card(page, key)                      # Stripe is off: no card actions
    grupni = text(card(page, "grupni"))
    assert "Cijena 60–80 € / paket" in grupni                         # the shop's reference price
    assert "Paket 12 treninga mjesečno" in grupni and "Iskorišteno 1 od 12 u ovom ciklusu" in grupni
    assert 'href="/raspored"><span><span class="t">Rezerviraj termin</span> →</span></a>' in card(page, "grupni")   # a running plan is a door
    assert 'href="/treninzi"><span><span class="t">Otvori online treninge</span> →</span></a>' in card(page, "online")
    assert "Iskorišteno" not in text(card(page, "individualni"))      # unlimited: no usage line

    # his own alone (the night of 30.11.2026: the others are Cjenik's)
    assert 'class="card plan' not in page.replace('class="card plan-card', "") and "mcAdd" not in page
    assert 'class="period"' not in page and "Pretplati se karticom" not in page

    # Računi: every uplata, newest first, its date and its plan, never how it was paid (30.11.2026)
    bills = section(page, "mcBills")
    rows = [text(r) for r in re.findall(r"<tr>(.*?)</tr>", bills, re.S)][1:]   # [0] is the header
    assert len(rows) == 4
    assert rows[-1] == "3.8.2026. Grupni trening"
    assert sorted(rows[:3]) == sorted(f"{config.today():{D}} {name}" for name in
                                      ("Grupni trening", "Individualni trening", "Online trening"))
    assert "Iznos" not in bills                                       # no amounts recorded: no column
    assert "Stripe portalu" not in page


def test_a_lapsed_plan_says_so_and_one_due_soon_counts_the_days():
    uid = make_user("ivan@test.local", plans=("grupni", "online"))
    today = config.today()
    lapsed = set_membership(uid, "grupni", next_payment=today - timedelta(days=20))   # dospijeće 13 days ago
    soon = set_membership(uid, "online", next_payment=today - timedelta(days=4))      # dospijeće in 3 days

    page = client_for("ivan@test.local").get("/moja-clanarina").text
    mine = section(page, "mcPlans")
    # active first, lapsed after
    assert re.findall(r'class="card plan-card (is-\w+)" id="plan-(\w+)"', mine) == \
        [("is-active", "online"), ("is-lapsed", "grupni")]
    g = card(page, "grupni")
    assert '<span class="chip lapsed"><span class="t">istekla</span></span>' in g
    # lapsed inside the month that began at its due date: an uplata buys
    # that month (the fixed month, 29.10.2026), so it starts at the due date
    # (until when it was valid: its Kraj since 15.12.2026, "istekla" its dospijeće until then)
    assert f"Članarina je vrijedila do {lapsed.next_payment:{D}} Nova uplata počinje od {lapsed.next_payment:{D}}" in text(g)
    assert "Rezerviraj termin" not in g                               # no door while lapsed
    gone = set_membership(uid, "grupni", next_payment=today - timedelta(days=40))   # a whole month unpaid
    g = card(client_for("ivan@test.local").get("/moja-clanarina").text, "grupni")
    assert f"Članarina je vrijedila do {gone.next_payment:{D}} Nova uplata počinje od dana uplate." in text(g)
    assert '<span class="chip due"><span><span class="t">dospijeva</span> za 3 dana</span></span>' in card(page, "online")
    assert "Otvori online treninge" in card(page, "online")           # still running: still a door
    assert f"Vrijedi do {soon.next_payment:{D}}" in text(card(page, "online"))

    set_membership(uid, "online", next_payment=today - timedelta(days=6))   # tomorrow, then today
    assert '<span class="chip due"><span><span class="t">dospijeva</span> sutra</span></span>' in client_for("ivan@test.local").get("/moja-clanarina").text
    set_membership(uid, "online", next_payment=today - timedelta(days=7))
    assert '<span class="chip due"><span><span class="t">dospijeva</span> danas</span></span>' in client_for("ivan@test.local").get("/moja-clanarina").text
    set_membership(uid, "online", next_payment=today)                  # due today: the grace week is the countdown
    assert '<span class="chip due"><span><span class="t">dospijeva</span> za 7 dana</span></span>' in client_for("ivan@test.local").get("/moja-clanarina").text
    set_membership(uid, "online", next_payment=today + timedelta(days=1))
    assert '<span class="chip ok"><span class="t">aktivna</span></span>' in client_for("ivan@test.local").get("/moja-clanarina").text


def test_member_without_a_plan_sees_why_where_the_plans_are_and_an_empty_ledger():
    make_user("sara@test.local")
    page = client_for("sara@test.local").get("/moja-clanarina").text
    assert 'id="mcPlans"' not in page                                  # no plans' section
    none = text(_until_next(page, _tag_start(page, 'class="card mc-none"'), 'class="mc-sec"'))
    assert "Nemaš aktivnu članarinu — bez nje rezervacija nije moguća." in none
    assert none.endswith("Planovi i cijene su u Cjeniku.")
    assert 'href="/cjenik' not in page.split("<main")[1]              # its tab is the way there (the owner: no link)
    assert "Još nema zabilježenih uplata." in section(page, "mcBills")
    assert "<table" not in page


# ---------- the fixed month (29.10.2026) ----------

def test_the_month_is_fixed_an_uplata_buys_the_month_from_the_due_date(monkeypatch):
    """The owner: the membership month runs from due date to due date and
    never moves while the client keeps paying. Due 1.5.: paying on 28.4.
    (early), 7.5. (the grace week, on trust) or 12.5. (locked out since 8.5.,
    the month still running) all buy 1.5.-1.6.; 2.6., after a whole month
    unpaid, starts afresh, 2.6.-2.7. A plan never held starts from today.
    db.next_cycle says it before; record_payment does it."""
    uid = make_user("ivan@test.local", plans=("grupni",))
    due = date(2026, 5, 1)
    for paid, buys in ((date(2026, 4, 28), date(2026, 6, 1)), (date(2026, 5, 7), date(2026, 6, 1)),
                       (date(2026, 5, 12), date(2026, 6, 1)), (date(2026, 6, 2), date(2026, 7, 2))):
        monkeypatch.setattr(config, "today", lambda paid=paid: paid)
        m = set_membership(uid, "grupni", next_payment=due)
        assert db.next_cycle(m, paid) == (buys, buys + timedelta(days=7)), paid
        m = db.record_payment(uid, "grupni")
        assert (m.paid_on, m.next_payment, m.dospijece) == (paid, buys, buys + timedelta(days=7)), paid
    assert db.next_cycle(None, date(2026, 5, 12)) == (date(2026, 6, 12), date(2026, 6, 19))
    fresh = make_user("sara@test.local")
    assert db.record_payment(fresh, "online").next_payment == date(2026, 7, 2)   # new: from today (2.6.)


def test_clanarine_says_what_an_uplata_buys_and_the_flash_names_the_same_dates():
    """Before an uplata is recorded, each plan's row says what it buys
    (db.next_cycle), the add form says it for a plan not held, "od danas";
    the flash after it names the same dates. Since 15.12.2026 in the
    member's words (the owner: staff's pages "should switch to the same
    wording"): Kraj "vrijedi do" (or "produljuje do"), the next payment
    "najkasnije do" dospijeće ("vrijedi do" dospijeće until then)."""
    make_user("trener@test.local", is_trainer=True)
    uid = make_user("ivan@test.local", plans=("grupni", "online"))
    today = config.today()
    due = today - timedelta(days=3)                                     # in the grace week
    set_membership(uid, "grupni", next_payment=due)
    gone = today - timedelta(days=45)                                   # a whole month unpaid
    set_membership(uid, "online", next_payment=gone)
    t = client_for("trener@test.local")
    row = member_card(t.get("/clanarine").text, "ivan@test.local")
    for start in (add_month(due), add_month(today)):                    # grupni's month, online's fresh one
        line = (f'<div class="hint next-cycle">Uplata produljuje do {start:%-d.%-m.} '
                f'(sljedeća uplata najkasnije do {start + timedelta(days=7):%-d.%-m.})</div>')
        assert line in row, line
    nxt = add_month(today)
    assert (f'<p class="hint next-cycle" data-month>Uplata: od danas do {nxt:%-d.%-m.} '
            f'(sljedeća uplata najkasnije do {nxt + timedelta(days=7):%-d.%-m.})</p>') in row
    lines = re.findall(r'class="hint next-cycle"[^>]*>([^<]*)<', row)
    assert lines and not [said for said in lines if "vrijedi do" in said], lines
    r = t.post(f"/clanarine/{uid}/uplata", data={"plan": "grupni"}, follow_redirects=False)
    m = {x.plan: x for x in db.memberships_for(uid)}["grupni"]
    assert m.next_payment == add_month(due)                             # the month that began at the due date
    assert unquote(r.headers["location"]) == (
        f"/clanarine?ok=Grupni trening: uplata evidentirana — vrijedi do {add_month(due):{D}}, "
        f"sljedeća uplata najkasnije do {add_month(due) + timedelta(days=7):{D}}")


def trust(uid: int, plan: str) -> int:
    """A plan's termini on trust as /clanarine reads them (db.trust_counts,
    one statement for every lapsed plan of the page since 29.11.2026; a
    call of trust_bookings per plan until then)."""
    return db.trust_counts([m for m in db.memberships_for(uid) if m.plan == plan]).get((uid, plan), 0)


def test_a_lapsed_plans_grace_week_termini_show_on_trust_until_an_uplata():
    """The grace week is on trust: due 1.5., the client trains through 8.5.
    unpaid. A lapsed plan whose grace week holds his termini (next_payment
    through dospijeće, not canceled) says so in its row, in amber, until a
    payment lands, whichever month it buys; a plan still running says
    nothing."""
    from qmt.models import Booking
    make_user("trener@test.local", is_trainer=True)
    uid = make_user("ivan@test.local", plans=("grupni",))
    today = config.today()
    due = today - timedelta(days=10)                                    # dospijeće 3 days ago: lapsed

    def termin(day: date, canceled: bool = False):
        sid = db.add_oneoff_session("Grupni trening", datetime(day.year, day.month, day.day, 18, tzinfo=config.TZ),
                                    60, 8, None)
        with db.session_scope() as s:
            s.add(Booking(user_id=uid, session_id=sid))
        if canceled:
            db.set_session_canceled(sid, True)

    for day in (due, due + timedelta(days=4), due + timedelta(days=7)):  # the grace week, both ends counted
        termin(day)
    termin(due + timedelta(days=2), canceled=True)                      # called off: not counted
    termin(due - timedelta(days=2))                                     # the paid month: not counted
    t = client_for("trener@test.local")

    def note() -> str | None:
        m = re.search(r'<div class="trust">(.*?)</div>', member_card(t.get("/clanarine").text, "ivan@test.local"))
        return m and m.group(1)

    set_membership(uid, "grupni", next_payment=due)
    assert trust(uid, "grupni") == 3
    assert note() == "3 termina na povjerenje — neplaćeno"
    set_membership(uid, "grupni", next_payment=due + timedelta(days=4))   # still in its grace week: running
    assert note() is None
    set_membership(uid, "grupni", next_payment=due)
    db.record_payment(uid, "grupni")                                    # paid: the month from the due date
    assert trust(uid, "grupni") == 0 and note() is None
    set_membership(uid, "grupni", next_payment=today - timedelta(days=40))   # a month gone: a fresh start
    termin(today - timedelta(days=38))
    assert note() == "1 termin na povjerenje — neplaćeno"
    db.record_payment(uid, "grupni")
    assert note() is None


# ---------- the links that lead here ----------

def test_every_way_to_the_prices_leads_to_cjenik_and_to_his_own_plans_here():
    uid = make_user("ivan@test.local", plans=("grupni",))
    make_user("ana@test.local")
    make_user("trener@test.local", is_trainer=True)
    ivan, ana = client_for("ivan@test.local"), client_for("ana@test.local")

    page = ivan.get("/raspored").text
    # the nav tab, "Moja članarina" since 26.10.2026, and no account-menu
    # item beside it: one way there, never two (20.10.2026; staff have the
    # tab too since 26.10.2026, below)
    assert '<a href="/moja-clanarina" class="">Moja članarina</a>' in page
    assert '<a href="/moja-clanarina" class="on">Moja članarina</a>' in ivan.get("/moja-clanarina").text
    menu = page[page.index('id="userMenu"'):page.index('onclick="qmtToggleTheme()"')]
    assert 'href="/moja-clanarina"' not in menu and "<span>Moja članarina</span>" not in page
    # the timetable lists no plans since 18.10.2026 (the tab's page holds
    # them): no block, no lines, no link of its own while a plan runs
    for gone in ("<h2>Moja članarina", "Grupni trening · aktivna", "Moja članarina →",
                 'class="hint gate-line"', "mtable", "povijest plaćanja"):
        assert gone not in page, gone
    # with none running, a lapsed plan's too, the booking gate's one line
    set_membership(uid, "grupni", next_payment=config.today() - timedelta(days=30))
    page = ivan.get("/raspored?view=week").text                          # the week's line (the month opens /raspored)
    assert '<p class="hint gate-line"><span class="t">Nemaš aktivnu članarinu — bez nje rezervacija nije moguća.</span> ' in page
    # the lapsed plan is the tab's to show (the avatar menu's head says his
    # status to a screen reader alone since 28.11.2026, _status.html's unseen label)
    assert "istekla" not in re.sub(r'<span class="st-sr">[^<]*</span>', "", page)

    # without a plan: the timetable, its month page and the plan gate's alert
    # (since 1.12.2026 the timetable's lead to the gym's cards, whose buttons
    # open the payment windows: Cjenik sells nothing; the alert's still to
    # the plan's price there, as its words say)
    assert '<a class="btn btn-sm" href="/#dvorana"><span class="t">Odaberi plan →</span></a>' in ana.get("/raspored?view=week").text
    # the month: under its open day the week's gate (15.12.2026), a month with no day open its own line
    assert '<a class="btn btn-sm" href="/#dvorana"><span class="t">Odaberi plan →</span></a>' in ana.get("/raspored?view=month").text
    later = f"{add_month(config.today().replace(day=1)):%Y-%m}"
    assert ('<a class="act" href="/#dvorana"><span class="t">Odaberi plan →</span></a>'
            in ana.get(f"/raspored?view=month&month={later}").text)
    sid = db.add_oneoff_session("Grupni trening", datetime.now(config.TZ) + timedelta(days=1), 60, 8, None)
    loc = ana.post(f"/book/{sid}", data={"week": ""}, follow_redirects=False).headers["location"]
    assert '<a class="act" href="/cjenik#plan-grupni"><span class="t">Pogledaj cjenik →</span></a>' in ana.get(loc).text

    # the profile keeps the person's own data and a way to the rest
    profil = ivan.get("/profil").text
    assert '<a class="act" href="/moja-clanarina"><span class="t">Moja članarina — planovi, uplate i računi →</span></a>' in profil
    for gone in ("Povijest plaćanja", "Dospijeće plaćanja", "/placanje/portal"):
        assert gone not in profil, gone

    # the landing: a member's card for a plan he does not hold opens its
    # confirmation in place (30.11.2026: no longer this page)
    home = ivan.get("/").text
    assert 'href="/pretplata/start" data-window="period"><span class="t">Odaberi plan →</span></a>' in home
    assert "/moja-clanarina#plan-online" not in home

    # the trainer manages members elsewhere (the admin's Članovi → Trenutne
    # članarine): no membership links for him, but the member's row has the
    # tab since 26.10.2026 (since 28.11.2026 his member view's bar): it is
    # where he edits the plans' texts (the page shows him no plans of his
    # own). The account menu has no item for it any more.
    t = client_for("trener@test.local")
    t.post("/pogled", data={"view": "member"})
    for path in ("/raspored", "/profil"):
        page = t.get(path).text
        assert '<a href="/moja-clanarina" class="">Moja članarina</a>' in page, path   # the nav tab
        assert "Moja članarina →" not in page, path                        # the member links
        menu = page[page.index('id="userMenu"'):page.index('onclick="qmtToggleTheme()"')]
        assert 'href="/moja-clanarina"' not in menu, path                  # no menu item
        assert "<span>Moja članarina</span>" not in page, path


def test_the_profile_and_the_account_menu_show_the_whole_email():
    """The email again on /profil (20.10.2026, the owner: "the email address
    should show somewhere in the 'Profil' tab"; the 18.10. task had dropped
    the Račun card with the plans): under the basic-info form, above the
    link to the plans, the Račun card says it as plain text, not a field,
    and since when the account exists, in the studio's time zone. The
    account menu's header cuts a long address with an ellipsis on a desktop,
    so its line carries the whole address as its title, for a hover."""
    uid = make_user("ivan@test.local", plans=("grupni",))
    page = client_for("ivan@test.local").get("/profil").text
    start = page.index('<div class="card acct">')
    card = page[start:page.index("</div>", start)]
    since = db.get_user(uid).created_at.astimezone(config.TZ)
    assert '<h2><span class="t">Račun</span></h2>' in card and '<p class="mail">ivan@test.local</p>' in card
    assert f'<span class="t">Registriran/a od</span> {since:%-d.%-m.%Y.}' in card and "<input" not in card
    assert page.index('action="/profil"') < start < page.index('class="card mc-link"')
    assert '<span class="mail" title="ivan@test.local">ivan@test.local</span>' in page   # the menu's header


# ---------- the page's own words (copy slots, 18.10.2026) ----------

def test_the_headings_and_the_plans_names_are_the_owners_text_on_this_page_only():
    """The page's own words are copy slots: its headings and the plans'
    names, on a held plan's card here and on every plan's on Cjenik. A name
    is these two pages' own: edited to "Grupa", their cards say it, while the
    pages that name the app's records keep PLAN_LABELS, the trainer's
    /clanarine and this page's ledger among them."""
    make_user("ivan@test.local", plans=("grupni",))
    make_user("sara@test.local")
    make_user("trener@test.local", is_trainer=True)
    t = client_for("trener@test.local")
    for key, txt in (("plan.grupni.name", "Grupa"),
                     ("plan.individualni.name", "Jedan na jedan"), ("clanarina.h.bills", "Uplate")):
        assert t.post(f"/copy/{key}", data={"text": txt}).json() == {"ok": True, "text": txt, "default": False}, key

    page = client_for("ivan@test.local").get("/moja-clanarina").text
    assert '<h2 id="pc-grupni"><span class="t">Grupa</span></h2>' in card(page, "grupni")   # his plan's card (an h2 since 7.12.2026)
    assert '<h2 id="mcBills"><span class="t">Uplate</span></h2>' in page
    bills = section(page, "mcBills")
    assert "Grupni trening" in bills and "Grupa<" not in bills       # the ledger names the record
    sara = client_for("sara@test.local").get("/cjenik").text           # and Cjenik's cards
    for key, name in (("individualni", "Jedan na jedan"), ("grupni", "Grupa")):
        assert f'<h3 class="plan-h"><span class="t">{name}</span></h3>' in card(sara, key), key

    clanarine = t.get("/clanarine").text                              # the app's own names stay
    assert "<strong>Grupni trening</strong>" in clanarine and "Grupa<" not in clanarine
    assert 'data-copy="plan.' not in clanarine                       # and are no slot there
    # the editor gets every one to open, each on its page
    editor, prices = t.get("/moja-clanarina").text, t.get("/cjenik").text
    assert 'data-copy="clanarina.h.bills"' in editor
    for key in ("cjenik.title", "cjenik.lead", *(f"plan.{p}.name" for p in PLAN_TYPES if p not in ("online", "prehrana"))):
        assert f'data-copy="{key}"' in prices, key
    assert 'data-copy="plan.online.name"' not in prices              # the tiers: their cards' titles


def test_the_no_plan_card_is_the_owners_text_and_the_editor_sees_it_as_a_preview():
    """A member without a plan sees the card in place of Tvoji planovi, its
    two sentences the clanarina.none.* slots, and the empty ledger's line is
    a slot too. The trainer and the owner hold no plans and are told no
    membership talk, so the card would be on no page they open: an editor
    gets it as a preview, in the section under its heading, after a caption
    that says whose view it is (static, not a slot). (The line under
    "Pretplati se karticom" was a slot of its own, clanarina.card_hint,
    until 21.10.2026: a line of every Dodaj plan card's one text since.)"""
    make_user("sara@test.local")
    make_user("trener@test.local", is_trainer=True)
    db.set_copy("clanarina.none.title", "Bez plana nema rezervacija.", None)
    db.set_copy("clanarina.none.text", "Javi se u dvorani.", None)
    db.set_copy("clanarina.bills.empty", "Nema uplata.", None)

    page = client_for("sara@test.local").get("/moja-clanarina").text
    none = _until_next(page, _tag_start(page, 'class="card mc-none"'), 'class="mc-sec"')
    assert '<p><span class="t">Bez plana nema rezervacija.</span></p>' in none
    assert '<p class="hint"><span class="t">Javi se u dvorani.</span></p>' in none
    assert "Ovo vidi član bez članarine" not in page and 'id="mcPlans"' not in page
    assert '<p class="hint"><span class="t">Nema uplata.</span></p>' in section(page, "mcBills")

    page = client_for("trener@test.local").get("/moja-clanarina").text
    plans = section(page, "mcPlans")                                 # caption, the card
    assert 'class="plan-cards"' not in plans
    caption = plans.index('<p class="hint mc-preview">Ovo vidi član bez članarine:</p>')
    preview = plans[plans.index('<div class="card mc-none">'):]
    assert caption < plans.index('<div class="card mc-none">')
    for key, txt in (("clanarina.none.title", "Bez plana nema rezervacija."), ("clanarina.none.text", "Javi se u dvorani.")):
        assert f'data-copy="{key}"' in preview and f">{txt}</span>" in preview, key
    assert 'data-copy="clanarina.bills.empty"' in section(page, "mcBills")
    assert "Pretplati se karticom" not in page                       # no card payments for anyone


def test_the_tab_not_a_line_on_clanarine_leads_to_the_members_page():
    """The trainer's way to the members' page was an account-menu item that
    was easy to miss (the owner, 18.10.2026: "How will my friend be able to
    even change the 'moja članarina' tab then?"), so /clanarine said under
    its lead where the members' page is, until 26.11.2026 (build 4; the
    owner: "I would also remove this, this is now obsolete"): /clanarine,
    the trainer's and the owner's page for the members' payments
    ("Trenutne članarine" since 26.10.2026, Admin ▾'s item), has its lead
    and then the members' cards, each card neither "Karton →" nor "Kao
    član →" (the same day). The bar's way there is one, never two: since
    26.10.2026 the Moja članarina tab in staff's member row (since
    28.11.2026 the member view's bar: /clanarine is an admin page, whose
    admin bar has no such tab), for the trainer and for an owner who does
    not train alike, and no menu item. A client never reaches
    /clanarine."""
    ivan = make_user("ivan@test.local", plans=("grupni",))
    make_user("trener@test.local")                                   # the owner (OWNER_EMAIL), not a trainer
    make_user("coach@test.local", is_trainer=True)                   # a trainer
    for email in ("coach@test.local", "trener@test.local"):
        c = client_for(email)
        page = c.get("/clanarine").text
        main = page.split("<main")[1]
        assert "Stranica koju vide članovi" not in text(page) and "Moja članarina →" not in page, email
        assert 'href="/moja-clanarina"' not in main, email               # no link to it on the page itself
        assert 'action="/kao' not in main and 'href="/karton/' not in main, email   # nor a member's two buttons
        assert "Karton →" not in main and "Kao član →" not in main, email
        assert f'action="/clanarine/{ivan}/uplata"' in main, email      # his card is there
        assert "<title>Trenutne članarine — QMT</title>" in page, email
        assert 'href="/moja-clanarina"' not in page, email              # the admin bar: none
        c.post("/pogled", data={"view": "member"})
        page = c.get("/").text                                           # the member view's bar: the tab
        assert '<a href="/moja-clanarina" class="">Moja članarina</a>' in page, email   # the nav tab
        assert "<span>Moja članarina</span>" not in page, email        # no account-menu item
    assert client_for("ivan@test.local").get("/clanarine").status_code == 403
    r = TestClient(app).get("/clanarine", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"


def test_no_price_carries_a_note_and_prehranas_hint_keeps_the_two_amounts():
    """_plan_price.html prints no note under a price since 21.10.2026 (the
    price.<plan>.note slots went): not under a held plan's Cijena, not for
    the editor. Prehrana's hint, the MojiMakrosi add-on's two amounts
    (addon.dvorana, addon.online), prints under a member's own card's
    Cijena and nowhere on Cjenik (tests/test_cjenik.py)."""
    make_user("trener@test.local", is_trainer=True)
    make_user("ivan@test.local", plans=("grupni", "rehabilitacija", "prehrana"))
    ivan = client_for("ivan@test.local").get("/moja-clanarina").text
    for key in ("grupni", "rehabilitacija"):                       # his own cards: the price alone under Cijena
        cijena = card(ivan, key).split('<dt><span class="t">Cijena</span></dt>')[1].split("</dd>")[0]
        assert cijena.count('<div class="price">') == 1 and "price-hint" not in cijena, key
    assert "8, 12 ili 16 treninga" not in card(ivan, "grupni")
    # (rehabilitacija's note, "paketi od 5 i 10 tretmana", went on 30.11.2026: any number of termini)
    assert "paketi od" not in "".join(s.default for s in copy.SLOTS.values() if type(s) is copy.Slot)
    # each price over its bazna cijena, each add-on amount with its own in brackets (23.11.2026)
    assert ("Cijena 3 € / mjesečno Bazna cijena na 10.9.2026. : 3 € 3 € uz dvoranu ( Bazna cijena na 10.9.2026. : 3 &nbsp;€) , "
            "5 € uz online ( Bazna cijena na 10.9.2026. : 5 &nbsp;€) Uplaćeno") in text(card(ivan, "prehrana"))
    editor = client_for("trener@test.local").get("/cjenik").text
    assert not re.search(r'data-copy="price\.\w+\.note"', editor)


# ---------- the online plan's tiers (20.10.2026) ----------
#
# The owner: "The online training tiers should be the same as the QMOVE tabs
# and depending which tier is paid/unlocked, that tier the user is only
# allowed to use." Membership.tier (start / pro / elite: the landing's three
# QMove cards), recorded with each uplata on /clanarine; the landing owns one
# card, this page names it. The app's gates stay per plan: any active online
# plan opens /treninzi (tests/test_karton.py), whatever its tier.

def _migration(file: str):
    """An Alembic revision's module, loaded from its file."""
    path = pathlib.Path(__file__).parents[1] / "alembic" / "versions" / file
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return mod


def _run(step) -> None:
    """A revision's upgrade() or downgrade(), run for real on qmt_test."""
    with db.engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        step()


def test_the_migration_gives_every_online_membership_the_base_tier_and_back():
    """914d4b4556e5 adds memberships.tier and gives every online row already
    there 'start', the base tier (prod has one, Marko Horvat's); every other
    plan's stays NULL. Run on qmt_test as a database from before the revision
    is: the rows there, the column not. Downgrade drops the column."""
    mig = _migration("914d4b4556e5_membership_online_tier.py")
    ivan = make_user("ivan@test.local", plans=("online", "grupni"))
    ana = make_user("ana@test.local", plans=("online",))
    with db.engine.begin() as conn:
        conn.execute(sa_text("ALTER TABLE memberships DROP COLUMN tier"))
    _run(mig.upgrade)
    with db.engine.begin() as conn:
        rows = {tuple(r) for r in conn.execute(sa_text("SELECT user_id, plan, tier FROM memberships"))}
    assert rows == {(ivan, "online", "start"), (ivan, "grupni", None), (ana, "online", "start")}
    assert db.online_tier(ivan) == "start"                              # the app reads it
    _run(mig.downgrade)
    assert "tier" not in {c["name"] for c in sa_inspect(db.engine).get_columns("memberships")}


def test_each_uplata_restates_the_online_tier_and_no_other_plan_has_one():
    """record_payment(tier=): an online uplata names its QMove tier and the
    next one restates it; none named, or a word that is no tier, keeps the
    row's tier (a Stripe renewal names none: it never demotes a member),
    START for a new row. No other plan has one, whatever is passed (grupni keeps its own, the
    treninga a month). db.online_tier is the running online plan's: a row
    from before the tiers (NULL) reads as START, a lapsed plan or none as
    None."""
    uid = make_user("ivan@test.local")
    assert db.online_tier(uid) is None                                  # no online plan
    assert db.record_payment(uid, "online", tier="pro").tier == "pro"
    assert db.online_tier(uid) == "pro"
    assert db.record_payment(uid, "online", tier="elite").tier == "elite"   # the next uplata restates it
    assert db.online_tier(uid) == "elite"
    assert db.record_payment(uid, "online").tier == "elite"             # none named: the row's tier kept
    assert db.record_payment(uid, "online", tier="gold").tier == "elite"    # no such tier: kept too
    other = make_user("sara@test.local")
    assert db.record_payment(other, "online").tier == "start"           # a new row, none named: the base tier
    g = db.record_payment(uid, "grupni", tier="pro", sessions_per_cycle=12)
    assert g.tier is None and g.sessions_per_cycle == 12                # grupni: no QMove tier, its own kept
    set_membership(uid, "online", tier=None)                            # a row from before the tiers
    assert db.online_tier(uid) == "start"
    set_membership(uid, "online", tier="pro", next_payment=config.today() - timedelta(days=8))
    assert db.online_tier(uid) is None and db.active_plan_kinds(uid) == {"grupni"}   # lapsed yesterday


def test_the_trainer_records_the_online_tier_and_the_flash_names_it():
    """POST /clanarine/{id}/uplata takes the QMove tier with plan=online, and
    the flash names it by its card's title, as grupni's names its treninga;
    the card renamed, the flash says the new name. None sent is START. With
    another plan a tier sent is ignored. A client is refused, as before."""
    make_user("trener@test.local", is_trainer=True)
    uid = make_user("ivan@test.local")
    t = client_for("trener@test.local")

    def uplata(**data) -> str:
        r = t.post(f"/clanarine/{uid}/uplata", data=data, follow_redirects=False)
        assert r.status_code == 303, r.status_code
        return unquote(r.headers["location"])

    loc = uplata(plan="online", tier="elite")
    m = {x.plan: x for x in db.memberships_for(uid)}["online"]
    assert m.tier == "elite"
    assert loc == (f"/clanarine?ok=Online trening (QMove ELITE): uplata evidentirana — "
                   f"vrijedi do {m.next_payment:{D}}, sljedeća uplata najkasnije do {m.dospijece:{D}}")
    db.set_copy("offer.online3.title", "", None)                        # the title emptied: the default names the tier
    assert copy.online_tier_names(db.copy_texts())["elite"] == "QMove ELITE"
    db.set_copy("offer.online3.title", "QMove ELITE+", None)            # the card renamed: the tier with it
    assert uplata(plan="online", tier="elite").startswith("/clanarine?ok=Online trening (QMove ELITE+): uplata evidentirana — ")
    # none sent: the row's tier is kept (a Stripe renewal names none); a new row with none sent is START
    assert "(QMove ELITE+)" in uplata(plan="online") and db.online_tier(uid) == "elite"
    fresh = make_user("sara@test.local")
    assert "(QMove START)" in unquote(t.post(f"/clanarine/{fresh}/uplata", data={"plan": "online"},
                                              follow_redirects=False).headers["location"])
    assert db.online_tier(fresh) == "start"
    loc = uplata(plan="grupni", tier="pro", sessions="12")              # grupni: the tier ignored
    g = {x.plan: x for x in db.memberships_for(uid)}["grupni"]
    assert g.tier is None and g.sessions_per_cycle == 12
    assert loc.startswith("/clanarine?ok=Grupni trening (12 treninga/mj): uplata evidentirana — ") and "QMove" not in loc
    r = client_for("ivan@test.local").post(f"/clanarine/{uid}/uplata", data={"plan": "online", "tier": "pro"},
                                           follow_redirects=False)
    assert r.status_code == 403 and db.online_tier(uid) == "elite"      # a client changes nothing


def tier_cards(page: str) -> dict[str, str]:
    """The landing's three QMove cards (#usluge) by their titles (a
    visitor's span or an editor's), each from its class list on."""
    offer = page.split('id="usluge"')[1].split("</section>")[0]
    return {re.search(r'<h3><span class="(?:ed )?t"[^>]*>(.*?)</span></h3>', markup).group(1): markup
            for markup in offer.split('<div class="card offer')[1:]}


def owned(cards: dict[str, str]) -> list[str]:
    """The cards marked as the visitor's own (.mine)."""
    return [name for name, markup in cards.items() if "mine" in markup[:markup.index('"')].split()]


def test_the_landing_owns_only_the_card_of_the_members_tier():
    """A member with the online plan owns one QMove card, his tier's: its
    border (.mine) and its button into the app, "✓ Otvori online
    treninge →". The other two offer him what any member gets, "Odaberi
    plan →" to the plan's card here. An uplata that moves him moves the
    card; a row from before the tiers (NULL) owns START; a member without
    the plan, or with a lapsed one, owns none. The gym's cards follow their
    plans as before."""
    ivan = make_user("ivan@test.local", plans=("grupni",))
    db.record_payment(ivan, "online", tier="pro")
    ana = make_user("ana@test.local")
    with db.session_scope() as s:                                       # inserted as before the tiers: NULL
        s.add(Membership(user_id=ana, plan="online", paid_on=config.today(), next_payment=add_month(config.today())))
    make_user("sara@test.local")
    make_user("trener@test.local", is_trainer=True)
    db.add_gym_card(None, copy.GYM_CARD_EXAMPLES[0])                    # Dvorana: his grupni's card
    c = client_for("ivan@test.local")
    # (its confirmation, in place, since 30.11.2026; the tier's own)
    choose = 'href="/pretplata/{}" data-window="period"><span class="t">Odaberi plan →</span></a>'

    page = c.get("/").text
    cards = tier_cards(page)
    assert list(cards) == ["QMove START", "QMove PRO", "QMove ELITE"]
    assert owned(cards) == ["QMove PRO"] and cards["QMove PRO"].startswith(' featured mine">')
    assert '<a class="btn btn-sm owned" href="/treninzi"' in cards["QMove PRO"]
    assert 'title="Aktivna članarina"><span>✓ <span class="t">Otvori online treninge</span> →</span></a>' in cards["QMove PRO"]
    assert page.count("Otvori online treninge") == 1
    for name, tier in (("QMove START", "start"), ("QMove ELITE", "elite")):
        assert f'<a class="btn btn-sm cta" {choose.format(tier)}' in cards[name] and "owned" not in cards[name], name
    gym = page.split('id="dvorana"')[1]                                 # the gym's cards: as before
    assert '<div class="card offer mine">' in gym and 'title="Aktivna članarina"><span>✓ <span class="t">Rezerviraj termin</span> →</span></a>' in gym

    client_for("trener@test.local").post(f"/clanarine/{ivan}/uplata", data={"plan": "online", "tier": "elite"})
    cards = tier_cards(c.get("/").text)                                 # moved to ELITE: the card moves
    assert owned(cards) == ["QMove ELITE"] and '✓ <span class="t">Otvori online treninge</span> →' in cards["QMove ELITE"]
    assert f'<a class="btn btn-sm" {choose.format("pro")}' in cards["QMove PRO"]   # featured: the red button again
    assert f'<a class="btn btn-sm cta" {choose.format("start")}' in cards["QMove START"]

    assert owned(tier_cards(client_for("ana@test.local").get("/").text)) == ["QMove START"]
    cards = tier_cards(client_for("sara@test.local").get("/").text)    # no online plan: none
    assert owned(cards) == []
    for tier, markup in zip(("start", "pro", "elite"), cards.values()):
        assert choose.format(tier) in markup, tier
    set_membership(ivan, "online", next_payment=config.today() - timedelta(days=8))   # lapsed: none
    assert owned(tier_cards(c.get("/").text)) == []
    assert owned(tier_cards(client_for("trener@test.local").get("/").text)) == []   # no plans of his own


def test_moja_clanarina_names_the_online_tier_by_its_cards_title():
    """The online plan's card here says its tier as grupni's says "12
    treninga mjesečno": a Paket fact, the tier's name, printed through the
    slot that titles its QMove card on the landing, so a rename through
    /copy/ shows on both pages. Grupni's Paket is as it was; a plan with no
    tier has none."""
    ivan = make_user("ivan@test.local", plans=("grupni", "individualni"))
    db.record_payment(ivan, "online", tier="pro")
    set_membership(ivan, "grupni", sessions_per_cycle=12)
    make_user("trener@test.local", is_trainer=True)
    c = client_for("ivan@test.local")

    page = c.get("/moja-clanarina").text
    online = card(page, "online")
    assert '<div><dt><span class="t">Paket</span></dt><dd><span class="t">QMove PRO</span></dd></div>' in online
    assert "Paket QMove PRO" in text(online)
    assert "Paket 12 treninga mjesečno" in text(card(page, "grupni")) and "QMove" not in card(page, "grupni")
    assert '<dt><span class="t">Paket</span></dt>' not in card(page, "individualni")

    r = client_for("trener@test.local").post("/copy/offer.online2.title", data={"text": "QMove PRO+"})
    assert r.json() == {"ok": True, "text": "QMove PRO+", "default": False}
    assert '<dd><span class="t">QMove PRO+</span></dd>' in card(c.get("/moja-clanarina").text, "online")
    assert owned(tier_cards(c.get("/").text)) == ["QMove PRO+"]        # the landing's card, the same slot


def member_card(page: str, email: str) -> str:
    """A member's card on /clanarine, up to the next member's (its own
    class since 29.11.2026, the inline style until then)."""
    head = '<div class="card cl-card"'
    return next(m for m in page.split(head)[1:] if f'<span class="hint">{email}</span>' in m)


def select_in(html: str, opening: str) -> list[tuple[str, bool, str]]:
    """The options of the select that opens with `opening`: (value, selected, text)."""
    select = html[html.index(opening):]
    return [(value, bool(sel), name) for value, sel, name in
            re.findall(r'<option value="([^"]*)"( selected)?>([^<]*)</option>', select[:select.index("</select>")])]


def test_the_clanarine_forms_offer_the_tiers_by_name():
    """/clanarine records the tier: the add form has a Paket select, the
    three QMove names, beside grupni's Treninga mjesečno, and an online row
    its own, on the member's tier, so the next uplata can move him (a row
    from before the tiers is on START). The names are the cards' titles,
    the gym owner's text. The markup carries both of the add form's selects
    (without JavaScript both show); the page's script shows the one that
    fits the chosen plan (tests/test_copy.py, in a browser)."""
    make_user("trener@test.local", is_trainer=True)
    ivan = make_user("ivan@test.local", plans=("grupni",))
    db.record_payment(ivan, "online", tier="pro")
    make_user("sara@test.local")
    db.set_copy("offer.online3.title", "QMove ELITE+", None)
    t = client_for("trener@test.local")
    names = [("start", "QMove START"), ("pro", "QMove PRO"), ("elite", "QMove ELITE+")]

    page = t.get("/clanarine").text
    add = member_card(page, "sara@test.local")
    start = add.index('<select name="plan"')                         # the add form
    add = add[start:add.index("</form>", start)]
    assert select_in(add, '<select name="tier" aria-label="Paket (samo online)"') == [(v, False, n) for v, n in names]
    assert select_in(add, '<select name="sessions" aria-label="Treninga mjesečno (samo grupni)"')[0] == ("", False, "neograničeno")
    assert " hidden" not in add                                         # the server hides neither

    def rows(page: str) -> dict[str, str]:
        """ivan's plan rows' uplata forms, by plan."""
        html = member_card(page, "ivan@test.local")
        return {plan: html[html.index(f'<input type="hidden" name="plan" value="{plan}">'):].split("</form>")[0]
                for plan in ("grupni", "online")}

    online = rows(page)["online"]
    assert select_in(online, '<select name="tier" aria-label="Paket"') == [(v, v == "pro", n) for v, n in names]
    assert 'name="tier"' not in rows(page)["grupni"] and 'name="sessions"' in rows(page)["grupni"]
    assert 'name="sessions"' not in online
    set_membership(ivan, "online", tier=None)                           # a row from before the tiers: START
    online = rows(t.get("/clanarine").text)["online"]
    assert select_in(online, '<select name="tier" aria-label="Paket"') == [(v, v == "start", n) for v, n in names]


# ---------- a wrong uplata undone, an uplata asked first, the page on a phone (29.11.2026) ----------
#
# The owner, of the code check's finding ("A wrong payment cannot be
# corrected. I recommend a 'Poništi zadnju uplatu' button plus a confirm
# step. On a phone the 'Evidentiraj uplatu' button is also off-screen to
# the right."): "fix the 'evidentiraj uplatu' problem, the 'Poništi zadnju
# uplatu' is a button for the admins only right?" Staff alone; a member sees
# nothing of it but its effect: his plan's dates as before the mistaken
# uplata, the uplata gone from his "Računi".

def ledger(uid: int) -> list[Payment]:
    """Every payment of a member, the oldest first, the void ones too."""
    with db.session_scope() as s:
        return list(s.scalars(select(Payment).where(Payment.user_id == uid).order_by(Payment.id)))


def state(uid: int, plan: str):
    """A membership as an undo puts it back: (paid_on, next_payment,
    sessions_per_cycle, tier, stripe_subscription_id, cancel_at_period_end),
    or None when he does not hold the plan."""
    m = {x.plan: x for x in db.memberships_for(uid)}.get(plan)
    return None if m is None else (m.paid_on, m.next_payment, m.sessions_per_cycle, m.tier,
                                   m.stripe_subscription_id, m.cancel_at_period_end)


def test_the_undo_migration_adds_its_three_columns_and_takes_them_away():
    """7f2c9e4b1a63, run on qmt_test as before it (payments with none of its
    three columns, two uplate in it): the columns as the model has them,
    voided_at a timestamp with its zone, voided_by a key to users (SET
    NULL), before a text, each NULL; every row there NULL in all three, so
    an uplata recorded until then is not undoable (nothing says what was
    before it). Downgrade drops them, the rows staying; a second upgrade
    makes them again."""
    from alembic.autogenerate import compare_metadata

    mig = _migration("7f2c9e4b1a63_payments_void.py")
    assert (mig.revision, mig.down_revision) == ("7f2c9e4b1a63", "a3f6c1e8d47b")
    ivan = make_user("ivan@test.local", plans=("grupni", "online"))
    with db.engine.begin() as conn:                                          # the table as before the revision
        conn.execute(sa_text("ALTER TABLE payments DROP COLUMN voided_at, DROP COLUMN voided_by, DROP COLUMN before"))
    _run(mig.upgrade)
    with db.engine.connect() as conn:
        diffs = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert [d for d in diffs if "payments" in repr(d)] == []
    cols = {c["name"]: c for c in sa_inspect(db.engine).get_columns("payments")}
    assert all(cols[name]["nullable"] for name in ("voided_at", "voided_by", "before"))
    assert str(cols["before"]["type"]) == "TEXT" and getattr(cols["voided_at"]["type"], "timezone", False)
    assert str(cols["voided_by"]["type"]) == "INTEGER"
    fks = [fk for fk in sa_inspect(db.engine).get_foreign_keys("payments") if fk["constrained_columns"] == ["voided_by"]]
    assert [(fk["referred_table"], fk["referred_columns"], fk["options"].get("ondelete")) for fk in fks] == \
        [("users", ["id"], "SET NULL")]
    with db.engine.connect() as conn:
        rows = conn.execute(sa_text("SELECT voided_at, voided_by, before FROM payments WHERE user_id = :u"), {"u": ivan}).all()
    assert [tuple(r) for r in rows] == [(None, None, None), (None, None, None)]
    assert db.voidable_payments([ivan]) == {}                                # an uplata from before: not undoable
    with pytest.raises(db.BookingError):
        db.void_last_payment(ivan, "grupni", None)
    _run(mig.downgrade)
    assert not {"voided_at", "voided_by", "before"} & {c["name"] for c in sa_inspect(db.engine).get_columns("payments")}
    with db.engine.connect() as conn:
        assert conn.execute(sa_text("SELECT count(*) FROM payments")).scalar() == 2
    _run(mig.upgrade)
    assert {"voided_at", "voided_by", "before"} <= {c["name"] for c in sa_inspect(db.engine).get_columns("payments")}


def test_a_manual_uplata_keeps_the_plan_as_it_was_before_it():
    """record_payment writes Payment.before for an uplata staff record by
    hand ("dvorana" since 30.11.2026; a kartica of before it too):
    {"existed": false} for a plan the member did not hold, else the
    membership the moment before it (its two dates, its paket, its tier,
    its two Stripe fields, its extension), what an undo puts back. A Stripe
    invoice writes none. Payment.prior reads it, its dates as dates."""
    uid = make_user("ivan@test.local")
    db.record_payment(uid, "grupni", sessions_per_cycle=8)
    paid, nxt, *_ = state(uid, "grupni")
    db.record_payment(uid, "grupni", "kartica", sessions_per_cycle=12)
    db.record_payment(uid, "online", tier="pro")
    db.record_payment(uid, "online", tier="elite")
    db.record_payment(uid, "grupni", "stripe", stripe_invoice_id="in_1", stripe_subscription_id="sub_1")
    rows = ledger(uid)
    assert [r.method for r in rows] == ["dvorana", "kartica", "dvorana", "dvorana", "stripe"]
    assert json.loads(rows[0].before) == {"existed": False} == rows[0].prior
    assert json.loads(rows[1].before) == {"existed": True, "paid_on": paid.isoformat(), "next_payment": nxt.isoformat(),
                                          "sessions_per_cycle": 8, "tier": None, "stripe_subscription_id": None,
                                          "cancel_at_period_end": False, "extended": None, "packs": None}
    assert (rows[1].prior["paid_on"], rows[1].prior["next_payment"]) == (paid, nxt)
    assert rows[2].prior == {"existed": False} and rows[3].prior["tier"] == "pro"
    assert rows[4].before is None and rows[4].prior is None                 # a Stripe invoice: none
    assert all(r.voided_at is None and r.voided_by is None for r in rows)


def test_an_undone_uplata_puts_the_plan_back_and_counts_nowhere():
    """db.void_last_payment on a plan held before the uplata: the membership
    back to its `before` (its dates, its paket: grupni's 12 treninga back to
    8), the payment void (voided_at, voided_by the staff member who undid
    it), gone from the member's "Računi" (payments_for) and from
    /statistika (payment_stats); a booking made meanwhile stays. The online
    plan's tier back too. What it returns: the payment and the membership."""
    coach = make_user("trener@test.local", is_trainer=True)
    uid = make_user("ivan@test.local")
    today = config.today()
    db.record_payment(uid, "grupni", sessions_per_cycle=8)
    due = today - timedelta(days=3)                                          # the grace week, on trust
    set_membership(uid, "grupni", next_payment=due, paid_on=sub_month(due))
    was = state(uid, "grupni")
    db.record_payment(uid, "grupni", "kartica", sessions_per_cycle=12)
    assert state(uid, "grupni")[1:3] == (add_month(due), 12)
    sid = db.add_oneoff_session("Grupni trening", datetime.now(config.TZ) + timedelta(days=1), 60, 8, None)
    db.book(uid, sid)                                                        # booked meanwhile
    p, kept = db.void_last_payment(uid, "grupni", coach)
    assert state(uid, "grupni") == was and (kept.next_payment, kept.sessions_per_cycle) == (due, 8)
    assert (p.method, p.voided_by) == ("kartica", coach) and p.voided_at is not None
    assert [(r.method, r.voided_at is not None) for r in ledger(uid)] == [("dvorana", False), ("kartica", True)]
    assert db.user_booking_ids(uid, [sid]) == {sid}                          # the booking stays
    assert [r.method for r in db.payments_for(uid)] == ["dvorana"]           # his Računi
    stats = db.payment_stats()
    assert stats["plan_totals"] == {"grupni": 1} and "method_totals" not in stats
    assert stats["months"][0]["per_plan"] == {"grupni": 1}
    db.record_payment(uid, "online", tier="pro")
    db.record_payment(uid, "online", tier="elite")
    assert db.online_tier(uid) == "elite"
    db.void_last_payment(uid, "online", coach)
    assert db.online_tier(uid) == "pro"


def test_undone_one_after_the_other_the_first_removes_the_plan():
    """Undone, the uplata before it is the newest and may be undone in turn:
    two uplate undone one after the other, the membership back to the
    first's result, then gone (the first uplata found no plan: `existed`
    false); a third undo has nothing to undo, nothing changed."""
    coach = make_user("trener@test.local", is_trainer=True)
    uid = make_user("ivan@test.local")
    db.record_payment(uid, "grupni")
    after_first = state(uid, "grupni")
    db.record_payment(uid, "grupni")
    second, kept = db.void_last_payment(uid, "grupni", coach)
    assert state(uid, "grupni") == after_first and kept is not None
    first, kept = db.void_last_payment(uid, "grupni", coach)
    assert kept is None and state(uid, "grupni") is None and db.active_plan_kinds(uid) == set()
    assert [r.id for r in ledger(uid)] == [first.id, second.id] and all(r.voided_at for r in ledger(uid))
    with pytest.raises(db.BookingError, match="^Nema uplate koja se može poništiti.$"):
        db.void_last_payment(uid, "grupni", coach)
    assert db.payments_for(uid) == [] and db.voidable_payments([uid]) == {}


def test_an_undo_is_refused_where_there_is_nothing_to_undo():
    """Not offered (voidable_payments) and refused (NO_UNDO), nothing
    changed: an uplata from before 29.11.2026 (no `before`) newest, a Stripe
    payment newest, a plan removed with "Ukloni" after its uplata, a
    payment id that is not the newest undoable one (a page drawn before a
    newer uplata), a plan he never paid. Only the plan whose newest uplata
    can be undone is offered."""
    coach = make_user("trener@test.local", is_trainer=True)
    uid = make_user("ivan@test.local")
    db.record_payment(uid, "grupni")
    with db.engine.begin() as conn:                                          # as an uplata recorded until then
        conn.execute(sa_text("UPDATE payments SET before = NULL WHERE user_id = :u AND plan = 'grupni'"), {"u": uid})
    db.record_payment(uid, "online")
    db.record_payment(uid, "online", "stripe", stripe_invoice_id="in_9", stripe_subscription_id="sub_9")
    db.record_payment(uid, "individualni")
    assert db.remove_membership(uid, "individualni")
    db.record_payment(uid, "prehrana")
    db.record_payment(uid, "prehrana")
    older = [r.id for r in ledger(uid) if r.plan == "prehrana"][0]
    for plan, pid in (("grupni", None), ("online", None), ("individualni", None), ("prehrana", older),
                      ("rehabilitacija", None)):
        was = (state(uid, plan), [(r.id, r.voided_at) for r in ledger(uid)])
        with pytest.raises(db.BookingError, match="^Nema uplate koja se može poništiti.$"):
            db.void_last_payment(uid, plan, coach, payment_id=pid)
        assert (state(uid, plan), [(r.id, r.voided_at) for r in ledger(uid)]) == was, plan
    newest = [r.id for r in ledger(uid) if r.plan == "prehrana"][-1]
    held = {m.plan for m in db.memberships_for(uid)}                         # the page's rows: a removed plan has none
    assert {key: p.id for key, p in db.voidable_payments([uid]).items() if key[1] in held} == {(uid, "prehrana"): newest}
    page = client_for("trener@test.local").get("/clanarine").text
    assert [f["hidden"] for f in forms_of(member_card(page, "ivan@test.local")) if f["action"].endswith("/ponisti")] == \
        [{"plan": "prehrana", "payment": str(newest)}]


def at_once(uid: int, *calls) -> list:
    """Each call in a thread of its own while a third connection holds the
    member's row (FOR NO KEY UPDATE, as record_payment and void_last_payment
    take it first), until every call waits on it; then the row goes and they
    meet as requests sent at once do. Each call's result or exception."""
    out: list = [None] * len(calls)

    def run(i, fn):
        try:
            out[i] = fn()
        except Exception as e:                                               # noqa: BLE001 — the result to assert on
            out[i] = e

    holder = db.engine.connect()
    tx = holder.begin()
    holder.execute(sa_text("SELECT id FROM users WHERE id = :u FOR NO KEY UPDATE"), {"u": uid})
    threads = [threading.Thread(target=run, args=(i, fn)) for i, fn in enumerate(calls)]
    for th in threads:
        th.start()
    waiting = ("SELECT count(DISTINCT l.pid) FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid "
               "WHERE NOT l.granted AND a.datname = current_database()")
    with db.engine.connect() as probe:
        for _ in range(100):                                                 # 5 s at most
            if probe.execute(sa_text(waiting)).scalar() >= len(calls):
                break
            time.sleep(0.05)
    tx.commit()
    holder.close()
    for th in threads:
        th.join(15)
    return out


def test_two_undo_requests_at_once_undo_one_uplata():
    """Two undo requests at once (a double send, two staff on the page),
    each naming the uplata its page showed: one undoes it, the other is
    refused (it is no longer the newest undoable one), and the uplata
    before it stands: the membership as the first uplata left it, not
    removed. Two connections, both waiting on the member's row."""
    coach = make_user("trener@test.local", is_trainer=True)
    uid = make_user("ivan@test.local")
    db.record_payment(uid, "grupni")
    after_first = state(uid, "grupni")
    db.record_payment(uid, "grupni")
    newest = ledger(uid)[-1].id
    out = at_once(uid, lambda: db.void_last_payment(uid, "grupni", coach, payment_id=newest),
                  lambda: db.void_last_payment(uid, "grupni", coach, payment_id=newest))
    refused = [r for r in out if isinstance(r, Exception)]
    assert len(refused) == 1 and isinstance(refused[0], db.BookingError) and str(refused[0]) == db.NO_UNDO, out
    assert [r.voided_at is not None for r in ledger(uid)] == [False, True]
    assert state(uid, "grupni") == after_first


def test_an_undo_and_a_new_uplata_at_once_end_in_one_order_or_the_other():
    """An undo of the first uplata of a plan and a new uplata of it at once:
    one order or the other, never a membership at dates neither left.
    Undone first: the plan removed, then the new uplata starts it afresh
    (its `before` "existed": false). Recorded first: the new uplata extends
    the month (its `before` the first's result) and the undo, naming the
    first uplata, is refused: the new one is the newest."""
    coach = make_user("trener@test.local", is_trainer=True)
    uid = make_user("ivan@test.local")
    today = config.today()
    db.record_payment(uid, "grupni")
    first = ledger(uid)[0].id
    out = at_once(uid, lambda: db.void_last_payment(uid, "grupni", coach, payment_id=first),
                  lambda: db.record_payment(uid, "grupni"))
    rows = [(r.voided_at is not None, r.prior["existed"]) for r in ledger(uid)]
    plan = state(uid, "grupni")
    undone_first = (not isinstance(out[0], Exception) and rows == [(True, False), (False, False)]
                    and plan[:2] == (today, add_month(today)))
    recorded_first = (isinstance(out[0], db.BookingError) and rows == [(False, False), (False, True)]
                      and plan[:2] == (today, add_month(add_month(today)))
                      and ledger(uid)[1].prior["next_payment"] == add_month(today))
    assert undone_first != recorded_first, (out, rows, plan)                # exactly one of the two
    assert not isinstance(out[1], Exception), out


def test_two_first_uplate_at_once_take_turns():
    """Two first uplate of one plan at once (no membership row to lock: the
    second met the unique rule, an IntegrityError, until 29.11.2026): they
    take turns on the member's row, no error. The second, made after the
    first, extends the month the first started, as it would a minute later:
    one membership, two uplate, two months; its `before` the first one's
    result, so each may be undone in turn."""
    uid = make_user("ivan@test.local")
    today = config.today()
    out = at_once(uid, lambda: db.record_payment(uid, "grupni"), lambda: db.record_payment(uid, "grupni"))
    assert not [r for r in out if isinstance(r, Exception)], out
    rows = ledger(uid)
    assert [r.prior["existed"] for r in rows] == [False, True] and rows[1].prior["next_payment"] == add_month(today)
    assert len(db.memberships_for(uid)) == 1 and state(uid, "grupni")[1] == add_month(add_month(today))


def forms_of(card: str) -> list[dict]:
    """The forms in a card, each its action and attributes (unescaped) and
    the values of its hidden inputs."""
    out = []
    for attrs, body in re.findall(r"<form([^>]*)>(.*?)</form>", card, re.S):
        found = {"action": ""} | {k: unescape(v) for k, v in re.findall(r'([\w-]+)="([^"]*)"', attrs)}
        if found.get("method") != "post" or not found["action"]:        # a dialog's ✕, "Produlji"'s (its script's)
            continue
        found["hidden"] = dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)">', body))
        found["buttons"] = [unescape(b) for b in re.findall(r"<button[^>]*>([^<]*)</button>", body)]
        out.append(found)
    return out


def test_the_page_asks_before_recording_and_undoing_and_says_what_it_did():
    """/clanarine since 29.11.2026: both uplata forms ask before they post,
    since 7.12.2026 in the page's one dialog (#uplDlg, its three date
    fields), no longer base.html's confirm: each form carries what the
    dialog says (data-upl; the member, a row's plan and how it is held, the
    three dates the rule sets now, db.uplata_dates; a plan held by the
    month from before whose uplata is termini now, data-legacy; the add
    form data-new, a new plan's dates: today, today, a month on), and no
    data-confirm. "Poništi zadnju uplatu" (.act.act-quiet) after the
    uplata's form, only where the newest uplata can be undone, its form
    posting the plan and the payment's id, asking "Poništiti uplatu?" what
    it undoes and what the plan goes back to, "Poništi uplatu". The flashes
    say the uplata's day and what the plan is now; refused, the error's
    sentence. A member is refused (403), a plan that is none 400."""
    make_user("trener@test.local", is_trainer=True)
    ivan = make_user("ivan@test.local")
    sara = make_user("sara@test.local")
    today = config.today()
    db.record_payment(ivan, "grupni")                                       # its first: an undo removes it
    db.record_payment(ivan, "online", tier="pro")
    online_first = state(ivan, "online")
    db.record_payment(ivan, "online", tier="elite")                        # a renewal: back to the first's dates
    db.record_payment(ivan, "individualni")
    with db.engine.begin() as conn:                                          # as an uplata from before: no undo
        conn.execute(sa_text("UPDATE payments SET before = NULL WHERE user_id = :u AND plan = 'individualni'"),
                     {"u": ivan})
    t = client_for("trener@test.local")
    page = t.get("/clanarine").text
    ivan_forms, sara_forms = forms_of(member_card(page, "ivan@test.local")), forms_of(member_card(page, "sara@test.local"))
    ms = {m.plan: m for m in db.memberships_for(ivan)}
    names = dict(grupni="Grupni trening", individualni="Individualni trening", online="Online trening")
    asks = [(f["hidden"].get("plan"), f.get("data-label"), f.get("data-by"), f["data-dates"], "data-legacy" in f,
             "data-new" in f, f["data-who"]) for f in ivan_forms if f["action"] == f"/clanarine/{ivan}/uplata"]
    want = []
    for plan in ("grupni", "individualni", "online"):                        # the rows, in the plans' order
        by = "slots" if plan == "individualni" else "month"                  # held by the month from before: termini now
        want.append((plan, names[plan], by, " ".join(d.isoformat() for d in db.uplata_dates(ms[plan], plan, today)),
                     plan == "individualni", False, "ivan Test"))
    fresh = " ".join(d.isoformat() for d in (today, today, add_month(today)))
    want.append((None, None, None, fresh, False, True, "ivan Test"))
    assert asks == want
    due = ms["grupni"].next_payment                                          # a renewal paid early: from its due date
    assert want[0][3] == f"{today.isoformat()} {due.isoformat()} {add_month(due).isoformat()}"
    for f in ivan_forms + sara_forms:
        if f["action"].endswith("/uplata"):
            assert "data-upl" in f and "data-confirm" not in f and "data-confirm-title" not in f, f
    assert [(f["data-dates"], "data-new" in f) for f in sara_forms] == [(fresh, True)]
    for field in ('<dialog id="uplDlg" class="fb-modal upl-dlg"', '<input id="uplPaid" type="date" name="paid_on" required>',
                  '<input id="uplStart" type="date" name="start" required>', '<input id="uplEnd" type="date" name="end" required>',
                  '<button type="submit" class="btn btn-sm" id="uplGo">Evidentiraj</button>'):
        assert field in page, field
    undo = {f["hidden"]["plan"]: f for f in ivan_forms if f["action"] == f"/clanarine/{ivan}/ponisti"}
    assert sorted(undo) == ["grupni", "online"]                              # not individualni's (no before)
    newest = {r.plan: r.id for r in ledger(ivan)}
    back = online_first[1]
    assert {plan: (f["data-confirm-title"], f["data-confirm"], f["data-confirm-cta"], f["hidden"]["payment"], f["buttons"])
            for plan, f in undo.items()} == {
        # a date's own full stop ends its sentence: "uplata od 29.11.2026. Prije …", never "29.11.2026.."
        "grupni": ("Poništiti uplatu?", f"Grupni trening za ivan Test — uplata od {today:{D}} Prije te uplate člana "
                   "nije bilo na ovom planu: plan se uklanja.", "Poništi uplatu", str(newest["grupni"]),
                   ["Poništi zadnju uplatu"]),
        # since 15.12.2026 in the member's words: Kraj "vrijedi do", dospijeće "najkasnije do"
        "online": ("Poništiti uplatu?", f"Online trening za ivan Test — uplata od {today:{D}} Članarina se vraća na: "
                   f"vrijedi do {back:{D}}, sljedeća uplata najkasnije do {back + timedelta(days=7):{D}}", "Poništi uplatu",
                   str(newest["online"]), ["Poništi zadnju uplatu"])}
    assert not [f for f in undo.values() if ".." in f["data-confirm"]]
    card = member_card(page, "ivan@test.local")
    assert '<button class="act act-quiet" type="submit">Poništi zadnju uplatu</button>' in card
    assert card.index(f'action="/clanarine/{ivan}/uplata"') < card.index(f'action="/clanarine/{ivan}/ponisti"') \
        < card.index(f'action="/clanarine/{ivan}/ukloni"')                   # after "Evidentiraj uplatu", before Ukloni

    def undo_it(plan: str, payment=None, client=t):
        data = {"plan": plan} | ({"payment": str(payment)} if payment is not None else {})
        return client.post(f"/clanarine/{ivan}/ponisti", data=data, follow_redirects=False)

    assert undo_it("online", newest["individualni"]).headers["location"] == \
        "/clanarine?error=Nema%20uplate%20koja%20se%20mo%C5%BEe%20poni%C5%A1titi."   # another plan's id: none of this one's
    r = client_for("ivan@test.local").post(f"/clanarine/{ivan}/ponisti", data={"plan": "online", "payment": str(newest["online"])},
                                           follow_redirects=False)
    assert r.status_code == 403 and state(ivan, "online")[3] == "elite"      # a member changes nothing
    assert undo_it("bogus").status_code == 400
    r = undo_it("online", newest["online"])
    assert r.status_code == 303 and unquote(r.headers["location"]) == (
        f"/clanarine?ok=Online trening: uplata od {today:{D}} je poništena — vrijedi do {back:{D}}, "
        f"sljedeća uplata najkasnije do {back + timedelta(days=7):{D}}")
    assert state(ivan, "online") == online_first
    r = undo_it("grupni", newest["grupni"])
    assert unquote(r.headers["location"]) == f"/clanarine?ok=Grupni trening: uplata od {today:{D}} je poništena — plan je uklonjen."
    assert state(ivan, "grupni") is None
    r = undo_it("grupni", newest["grupni"])
    assert unquote(r.headers["location"]) == "/clanarine?error=Nema uplate koja se može poništiti."
    page = t.get(r.headers["location"]).text
    assert '<div class="alert" role="alert">\n      <span>Nema uplate koja se može poništiti.</span>' in page
    assert f'action="/clanarine/{ivan}/ponisti"' in page                     # online's first uplata, now its newest
    assert 'name="payment"' in member_card(page, "ivan@test.local") and "plan se uklanja" in member_card(page, "ivan@test.local")


def test_the_page_reads_as_much_for_five_members_as_for_fifty():
    """/clanarine's database work does not grow with its members (29.11.2026:
    a lapsed plan's trust count was three queries of its own, db.trust_bookings,
    for every lapsed plan): the same statements for 5 members as for 50, each
    with a running plan and a lapsed one that has a termin on trust, every
    plan's undo offered (db.voidable_payments, db.trust_counts: one each)."""
    from sqlalchemy import event

    make_user("trener@test.local", is_trainer=True)
    today = config.today()
    due = today - timedelta(days=10)                                         # dospijeće 3 days ago: lapsed
    at = datetime(due.year, due.month, due.day, 18, tzinfo=config.TZ) + timedelta(days=2)
    sid = db.add_oneoff_session("Individualni trening", at, 60, 100, None, kind="individualni")

    def members(start: int, n: int) -> None:
        for i in range(start, start + n):
            uid = make_user(f"clan{i}@test.local", plans=("grupni", "individualni"))
            set_membership(uid, "individualni", next_payment=due, paid_on=sub_month(due))
            with db.session_scope() as s:
                s.add(Booking(user_id=uid, session_id=sid))

    t = client_for("trener@test.local")

    def statements() -> tuple[int, str]:
        seen: list[str] = []

        def count(conn, cursor, statement, *args):
            seen.append(statement)

        t.get("/clanarine")                                                  # anything a first page reads once
        event.listen(db.engine, "before_cursor_execute", count)
        try:
            page = t.get("/clanarine").text
        finally:
            event.remove(db.engine, "before_cursor_execute", count)
        return len(seen), page

    members(0, 5)
    five, page = statements()
    assert page.count('<div class="trust">1 termin na povjerenje — neplaćeno</div>') == 5
    members(5, 45)
    fifty, page = statements()
    print(f"\n/clanarine's statements: {five} for 5 members, {fifty} for 50")
    assert five == fifty, (five, fifty)
    assert page.count('<div class="card cl-card"') == 50
    assert page.count('<div class="trust">1 termin na povjerenje — neplaćeno</div>') == 50
    assert page.count(">Poništi zadnju uplatu</button>") == 100


def test_the_search_keeps_the_members_it_finds_without_the_script():
    """/clanarine's search (29.11.2026; /kao's filter, base.html's qmtFilter,
    as it is typed): without the script "Traži" sends ?q= and the server
    draws every card, those whose member's name or email does not hold every
    word typed (models.matches, folded: "kovac" finds "Kovač") hidden, the
    count line "1 od 2 · prikaži sve", the box keeping the words; nothing
    found, "Nijedan član ne odgovara traženju „…”."; with no ?q= every card
    shown, both lines hidden. Each card's words for the script: its name and
    its email (data-find)."""
    make_user("trener@test.local", is_trainer=True)
    ana = make_user("ana@test.local")
    db.update_profile(ana, "Ana", "Kovač", date(1990, 1, 1), "")
    ivan = make_user("ivan@test.local")
    db.update_profile(ivan, "Ivan", "Horvat", date(1990, 1, 1), "")
    t = client_for("trener@test.local")

    def cards(page: str) -> list[tuple[str, bool]]:
        return [(unescape(find), bool(hidden)) for find, hidden in
                re.findall(r'<div class="card cl-card" data-find="([^"]*)"( hidden)?>', page)]

    page = t.get("/clanarine?q=kovac").text
    assert cards(page) == [("Ana Kovač · ana@test.local", False), ("Ivan Horvat · ivan@test.local", True)]
    assert ('<p class="hint cl-found" aria-live="polite"><span class="cl-n">1</span> od 2 · '
            '<a class="tlink" href="/clanarine">prikaži sve</a></p>') in page
    assert '<p class="cl-none" hidden>' in page
    assert ('<form class="cl-search" method="get" action="/clanarine" role="search">\n  <input type="search" name="q" '
            'value="kovac" placeholder="Ime ili email" aria-label="Traži člana po imenu ili emailu" autocomplete="off">\n'
            '  <button type="submit" class="btn-ghost btn-sm">Traži</button>') in page
    assert cards(t.get("/clanarine?q=IVAN%20horv").text) == [("Ana Kovač · ana@test.local", True),
                                                          ("Ivan Horvat · ivan@test.local", False)]
    page = t.get("/clanarine?q=xyz").text
    assert all(hidden for _, hidden in cards(page))
    assert '<p class="cl-none">Nijedan član ne odgovara traženju „<span class="cl-q">xyz</span>”.</p>' in page
    page = t.get("/clanarine").text
    assert not any(hidden for _, hidden in cards(page)) and '<p class="hint cl-found" aria-live="polite" hidden>' in page
    assert '<p class="cl-none" hidden>' in page and 'qmtFilter({form: document.querySelector("form.cl-search")' in page


# ---------- the page in a browser ----------

PORT = 8124    # test_copy's 8111, test_raspored_ui's / test_upitnik_ui's 8112, test_nav's 8113, test_programs' 8114,
               # test_player's 8115, test_karton's 8116, test_kao's 8117, test_gym's 8118, test_spol's 8119,
               # test_dvoranski's 8120, test_predlosci's 8121, test_status's 8122, test_one_send's 8123


@pytest.fixture(scope="module")
def server():
    import httpx
    import uvicorn

    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning", lifespan="off"))
    th = threading.Thread(target=srv.run, daemon=True)
    th.start()
    for _ in range(100):
        try:
            if httpx.get(f"http://127.0.0.1:{PORT}/healthz", timeout=1).status_code == 200:
                break
        except Exception:
            time.sleep(0.1)
    yield f"http://127.0.0.1:{PORT}"
    srv.should_exit = True
    th.join(timeout=5)


# What a phone must show of every card shown: no element scrolling sideways
# (an overflow that is not visible, wider inside than out), every button and
# select 40px tall at least and inside the window's width, and no word cut in
# two (a word of a text node whose letters sit on two lines; an email, a
# path or a hyphenated word may break at its own signs, as the audit allows).
PHONE = """() => {
  const vw = document.documentElement.clientWidth;
  const out = {overflow: document.documentElement.scrollWidth - vw, scrollers: [], small: [], outside: [], broken: []};
  for (const card of document.querySelectorAll('main .cl-card:not([hidden])')) {
    for (const el of card.querySelectorAll('*')) {
      if (getComputedStyle(el).overflowX !== 'visible' && el.scrollWidth > el.clientWidth + 1) out.scrollers.push(el.className || el.tagName);
    }
    for (const el of card.querySelectorAll('button, select')) {
      if (!el.getClientRects().length) continue;
      const r = el.getBoundingClientRect(), name = el.tagName + ' ' + el.textContent.trim().slice(0, 24);
      if (r.height < 40) out.small.push([name, Math.round(r.height)]);
      if (r.left < 0 || r.right > vw) out.outside.push(name);
    }
    const walk = document.createTreeWalker(card, NodeFilter.SHOW_TEXT);
    for (let n = walk.nextNode(); n; n = walk.nextNode()) {
      const el = n.parentElement;
      if (!el.getClientRects().length || el.closest('select')) continue;
      const words = /\\S+/g;
      let m;
      while ((m = words.exec(n.data))) {
        if (/[@\\/-]/.test(m[0])) continue;
        const r = document.createRange();
        r.setStart(n, m.index); r.setEnd(n, m.index + m[0].length);
        if (new Set([...r.getClientRects()].filter(x => x.width > 0).map(x => Math.round(x.top))).size > 1) out.broken.push(m[0]);
      }
    }
  }
  return out;
}"""

# A plan's row as a phone shows it: its blocks' tops, the dates' line, the
# form's width against its button's, and "Poništi zadnju uplatu" beside "Ukloni"
ROW = """f => {
  const tr = document.querySelector(f).closest('tr'), top = el => Math.round(el.getBoundingClientRect().top);
  const form = tr.querySelector('form.cl-pay'), go = form.querySelector('button'), sel = form.querySelector('select');
  const undo = tr.querySelector('form[action$="/ponisti"] button'), drop = tr.querySelector('form[action$="/ukloni"] button');
  return {display: getComputedStyle(tr).display, dates: [...tr.querySelectorAll('.cl-d')].map(td => td.textContent.trim()),
          nameTop: top(tr.querySelector('.cl-name')), stateTop: top(tr.querySelector('.cl-state')),
          dateTop: top(tr.querySelector('.cl-d')), selBottom: Math.round(sel.getBoundingClientRect().bottom),
          goTop: top(go), goWidth: Math.round(go.getBoundingClientRect().width), formWidth: Math.round(form.getBoundingClientRect().width),
          quiet: [top(undo), top(drop)], below: top(undo) > top(go)};
}"""


def test_clanarine_on_a_phone_and_on_a_desktop(server):
    """/clanarine in a browser (29.11.2026). At 390px (dark) and 360px
    (light), touch, with a member of long names holding two plans, grupni
    lapsed with two termini on trust and online running: no page overflow,
    no element scrolling sideways inside a card, every button and select
    40px tall at least and inside the window's width, no word cut in two;
    a plan is a stacked block, its name and status on one line, its three
    dates under them, its selects above "Evidentiraj uplatu" at the form's
    width, "Poništi zadnju uplatu" and "Ukloni" on one line under it. The
    search filters the cards as it is typed ("1 od 2 · prikaži sve", none
    found, "prikaži sve", ?q= followed). At 1280px the table with every
    column, nothing scrolling. Then at 390px an uplata recorded through its
    dialog (since 7.12.2026 #uplDlg, its dates as the rule sets them; its
    tier as chosen in the row's form, whose fields the dialog's form
    carries), the row's dates moved, and undone through the confirm
    dialog: the row's dates as before, the tier back. No page errors."""
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright

    make_user("trener@test.local", is_trainer=True)
    long = make_user("aleksandra.magdalena.vukovicevic@test.local")
    db.update_profile(long, "Aleksandra Magdalena", "Vukovićević Horvatović", date(1990, 1, 1), "")
    db.record_payment(long, "grupni", sessions_per_cycle=12)
    db.record_payment(long, "online", tier="pro")
    today = config.today()
    due = today - timedelta(days=10)
    set_membership(long, "grupni", next_payment=due, paid_on=sub_month(due))   # lapsed, dospijeće 3 days ago
    for day in (due, due + timedelta(days=3)):                                  # two termini on trust
        sid = db.add_oneoff_session("Grupni trening", datetime(day.year, day.month, day.day, 18, tzinfo=config.TZ),
                                    60, 8, None)
        with db.session_scope() as s:
            s.add(Booking(user_id=long, session_id=sid))
    ivan = make_user("ivan@test.local", plans=("grupni",))
    db.update_profile(ivan, "Ivan", "Horvat", date(1990, 1, 1), "")
    online = f'form.cl-pay[action="/clanarine/{long}/uplata"]:has(select[name="tier"])'
    grupni = f'form.cl-pay[action="/clanarine/{long}/uplata"]:has(select[name="sessions"])'
    problems, errors = [], []

    def check(ok: bool, what: str) -> None:
        if not ok:
            problems.append(what)

    def login(pg, theme: str) -> None:
        pg.goto(server + "/login")
        pg.evaluate(f"() => {{ localStorage.setItem('qmt-theme', '{theme}'); localStorage.setItem('qmt-a2hs', 'installed');"
                    " localStorage.setItem('qmt-phone', String(Date.now())); }")
        pg.fill("main input[name=email]", "trener@test.local")
        pg.fill("main input[name=password]", "lozinka123")
        with pg.expect_navigation():
            pg.click("main button[type=submit]")

    def page_at(browser, w: int, theme: str):
        phone = w < 600
        ctx = browser.new_context(viewport={"width": w, "height": 844 if phone else 900}, has_touch=phone, is_mobile=phone)
        pg = ctx.new_page()
        pg.on("pageerror", lambda e, w=w: errors.append(f"{w}px: {e}"))
        login(pg, theme)
        pg.goto(server + "/clanarine")
        pg.wait_for_load_state("networkidle")
        pg.evaluate("document.fonts.ready")
        return pg

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for w, theme in ((390, "dark"), (360, "light")):
            where = f"[{w}px {theme}]"
            pg = page_at(browser, w, theme)
            seen = pg.evaluate(PHONE)
            check(seen["overflow"] == 0, f"{where} the page overflows by {seen['overflow']}px")
            for key in ("scrollers", "small", "outside", "broken"):
                check(not seen[key], f"{where} {key}: {seen[key]}")
            for f in (grupni, online):
                row = pg.evaluate(ROW, f)
                check(row["display"] == "flex" and abs(row["nameTop"] - row["stateTop"]) <= 4, f"{where} {f}: name and status {row}")
                check(row["dateTop"] > row["nameTop"] and row["goTop"] >= row["selBottom"], f"{where} {f}: the order {row}")
                check(row["goWidth"] == row["formWidth"], f"{where} {f}: Evidentiraj uplatu {row['goWidth']} of {row['formWidth']}px")
                # "Produlji" (30.11.2026) and the undo share the first quiet
                # line; "Ukloni" is beside them where the three fit (390px
                # until 7.12.2026: at the designer's 19px text the three need
                # 332px, a phone's row is 319px at 390, so it wraps under
                # them there too, as at 360)
                check(row["below"], f"{where} {f}: the quiet actions {row}")
                check(row["dates"][0].startswith("Zadnja uplata ") and row["dates"][1].startswith("Sljedeća ")
                      and row["dates"][2].startswith("Dospijeće "), f"{where} {f}: the captions {row['dates']}")
            trust = pg.locator(f"tr:has({grupni}) .trust").inner_text()
            check(trust == "2 termina na povjerenje — neplaćeno", f"{where} the trust note {trust!r}")
            # the search, as it is typed
            box = pg.locator("form.cl-search input")
            check(box.is_visible() and not pg.locator("form.cl-search button").is_visible(), f"{where} the box, Traži hidden")
            box.fill("vuko")
            shown = pg.locator(".cl-card:visible")
            check(shown.count() == 1 and "Vukovićević" in shown.first.inner_text()
                  and pg.locator(".cl-found").inner_text() == "1 od 2 · prikaži sve", f"{where} 'vuko'")
            pg.wait_for_function("() => location.search === '?q=vuko'", timeout=3000)
            box.fill("xyz")
            check(pg.locator(".cl-card:visible").count() == 0
                  and pg.locator(".cl-none").inner_text() == "Nijedan član ne odgovara traženju „xyz”.", f"{where} 'xyz'")
            pg.locator(".cl-found a").tap()
            check(pg.locator(".cl-card:visible").count() == 2 and box.input_value() == ""
                  and pg.evaluate("location.pathname + location.search") == "/clanarine", f"{where} prikaži sve")
            pg.context.close()

        # 1280px: the table, every column in its card, nothing scrolling sideways
        pg = page_at(browser, 1280, "light")
        table = pg.evaluate("""() => [...document.querySelectorAll('main .cl-card')].map(card => {
            const t = card.querySelector('table'), wrap = card.querySelector('.cl-wrap'), c = card.getBoundingClientRect();
            return {display: getComputedStyle(t).display, wrap: wrap.scrollWidth - wrap.clientWidth,
                    heads: [...t.querySelectorAll('thead th')].map(th => {
                      const r = th.getBoundingClientRect();
                      return [th.textContent.trim(), r.width > 0 && r.left >= c.left && r.right <= c.right]; }),
                    cells: [...t.querySelectorAll('tbody tr')].map(tr => tr.children.length)};
          })""")
        for card in table:
            check(card["display"] == "table" and card["wrap"] == 0, f"[1280px] {card}")
            check(card["heads"] == [["Plan", True], ["Zadnja uplata", True], ["Sljedeća uplata", True], ["Dospijeće", True],
                                    ["Status", True], ["", True]], f"[1280px] the columns {card['heads']}")
            check(all(n == 6 for n in card["cells"]), f"[1280px] the cells {card['cells']}")
        check(pg.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth") == 0, "[1280px] overflow")
        pg.context.close()

        # an uplata through its dialog (7.12.2026: #uplDlg, its dates left as the rule sets them), then undone
        # through the confirm dialog
        pg = page_at(browser, 390, "dark")
        dates = lambda: pg.evaluate("f => [...document.querySelector(f).closest('tr').querySelectorAll('.cl-d')]"
                                    ".map(td => td.textContent.trim())", online)
        was = dates()
        pg.locator(f"{online} select[name=tier]").select_option("elite")
        pg.locator(f"{online} button[type=submit]").tap()
        # the dialog's words as written (its kicker prints in capitals)
        asked = tuple(pg.locator(s).text_content() for s in ("#uplWhat", "#uplWho", "#uplSays", "#uplGo"))
        nxt, until = db.next_cycle({m.plan: m for m in db.memberships_for(long)}["online"], today)
        back = {m.plan: m for m in db.memberships_for(long)}["online"].next_payment       # what the undo goes back to
        check(asked == ("Online trening", "Aleksandra Magdalena Vukovićević Horvatović",
                        f"Uplata produljuje do {nxt:{D}} (sljedeća uplata najkasnije do {until:{D}})", "Evidentiraj"),
              f"recording asks {asked}")
        with pg.expect_navigation():
            pg.locator("#uplGo").tap()
        pg.wait_for_load_state("networkidle")
        flash = pg.locator(".alert.ok").inner_text()
        moved = dates()
        newest = ledger(long)[-1]
        check(flash.startswith("Online trening (QMove ELITE): uplata evidentirana — ") and moved != was
              and (newest.method, db.online_tier(long)) == ("dvorana", "elite"), f"recorded: {flash!r} {moved} {newest.method}")
        pg.locator(f'tr:has({online}) form[action$="/ponisti"] button').tap()
        asked = tuple(pg.locator(s).text_content() for s in ("#confirmTitle", "#confirmText", "#confirmGo"))
        check(asked == ("Poništiti uplatu?", f"Online trening za Aleksandra Magdalena Vukovićević Horvatović — uplata od "
                        f"{today:{D}} Članarina se vraća na: vrijedi do {back:{D}}, sljedeća uplata najkasnije do "
                        f"{back + timedelta(days=7):{D}}", "Poništi uplatu"), f"undoing asks {asked}")
        with pg.expect_navigation():
            pg.locator("#confirmGo").tap()
        pg.wait_for_load_state("networkidle")
        flash = pg.locator(".alert.ok").inner_text()
        check(flash.startswith(f"Online trening: uplata od {today:{D}} je poništena — vrijedi do ")
              and dates() == was and db.online_tier(long) == "pro", f"undone: {flash!r} {dates()} against {was}")
        pg.context.close()
        browser.close()
    print("\n".join(problems + errors))
    assert not problems and not errors, f"{len(problems + errors)} problems, listed above"


def test_a_write_comes_back_with_the_search_it_was_sent_from_and_the_cards_are_in_the_alphabets_order():
    """Two of Fable's on top of the build (29.11.2026). The trainer who
    looked a member up and recorded his uplata comes back to the same
    search, the member under the flash, not the whole list: /clanarine's
    three writes carry the ?q= of the page they were sent from (the
    Referer, when it is this page's own address; another page's, or none,
    carries nothing). And the cards stand in the alphabet's order, as the
    admin's other lists of members (models.alpha_key: Č after C, before D),
    not in the database's collation."""
    make_user("trener@test.local", is_trainer=True)
    names = {"cc@test.local": ("Cvita", "Zorić"), "ch@test.local": ("Čedo", "Abramović"), "d@test.local": ("Dora", "Babić")}
    ids = {}
    for email, (first, last) in names.items():
        ids[email] = make_user(email)
        db.update_profile(ids[email], first, last, date(1990, 1, 1), "")
    t = client_for("trener@test.local")
    order = [unescape(f).split(" · ")[0] for f in re.findall(r'<div class="card cl-card" data-find="([^"]*)"', t.get("/clanarine").text)]
    assert order == ["Cvita Zorić", "Čedo Abramović", "Dora Babić"]

    cedo = ids["ch@test.local"]
    here = {"referer": "http://testserver/clanarine?q=%C4%8Dedo"}
    r = t.post(f"/clanarine/{cedo}/uplata", data={"plan": "grupni"}, headers=here, follow_redirects=False)
    loc = unquote(r.headers["location"])
    assert r.status_code == 303 and loc.startswith("/clanarine?q=čedo&ok=Grupni trening: uplata evidentirana — "), loc
    pid = db.voidable_payments([cedo])[(cedo, "grupni")].id
    r = t.post(f"/clanarine/{cedo}/ponisti", data={"plan": "grupni", "payment": str(pid)}, headers=here, follow_redirects=False)
    assert unquote(r.headers["location"]).startswith("/clanarine?q=čedo&ok=Grupni trening: uplata od "), r.headers["location"]
    r = t.post(f"/clanarine/{cedo}/ponisti", data={"plan": "grupni"}, headers=here, follow_redirects=False)
    assert unquote(r.headers["location"]) == "/clanarine?q=čedo&error=Nema uplate koja se može poništiti."
    t.post(f"/clanarine/{cedo}/uplata", data={"plan": "grupni"}, follow_redirects=False)
    r = t.post(f"/clanarine/{cedo}/ukloni", data={"plan": "grupni"}, headers=here, follow_redirects=False)
    assert unquote(r.headers["location"]) == "/clanarine?q=čedo&ok=Članarina je uklonjena."
    # another page's address, or none: nothing carried
    for headers in ({"referer": "http://testserver/kao?q=%C4%8Dedo"}, {}):
        r = t.post(f"/clanarine/{cedo}/uplata", data={"plan": "grupni"}, headers=headers, follow_redirects=False)
        assert unquote(r.headers["location"]).startswith("/clanarine?ok=Grupni trening: uplata evidentirana — "), headers


# ---------- "Produlji": a plan extended by some days (30.11.2026) ----------
#
# The owner: "Amir and admins should be able to extend the training plan of
# any user at any given time for a certain amount of days. This means the
# 'datum dospijeca' and everything else just translates. This will be used
# in cases of extraordinardy circumstances. I dont know how we will adjust
# the number of remaining training slots in that case, maybe scale it
# depending on the extension time?" Not scaled, his choice: the trainings
# paid for stay, with that much longer for them, and staff may add some.

def trained(uid: int, *days: date, kind: str = "grupni") -> None:
    """A booked termin of `kind` on each of the days, whatever the clock says."""
    with db.session_scope() as s:
        for d in days:
            sess = TrainingSession(title="Trening", kind=kind, capacity=db.own_places(kind, 8),
                                   starts_at=datetime(d.year, d.month, d.day, 18, tzinfo=config.TZ))
            s.add(sess); s.flush()
            s.add(Booking(user_id=uid, session_id=sess.id))


def plan_of(uid: int, plan: str = "grupni") -> Membership:
    return {m.plan: m for m in db.memberships_for(uid)}[plan]


def extensions(uid: int) -> list[PlanExtension]:
    """Every extension of a member, the oldest first, the void ones too."""
    with db.session_scope() as s:
        return list(s.scalars(select(PlanExtension).where(PlanExtension.user_id == uid).order_by(PlanExtension.id)))


def at_day(monkeypatch, day: date) -> None:
    monkeypatch.setattr(config, "today", lambda: day)


def test_an_extension_moves_the_dates_and_keeps_the_trainings_paid_for(monkeypatch):
    """The owner's own case: 8 trainings paid for 1.12.-1.1., two used, 10
    days added on 10.12.: the next payment 11.1., dospijeće 18.1., the cycle
    1.12.-11.1. with its start where it was, so what he used stays used (a
    month counted back from 11.1. would drop the first days' trainings and
    give them to him again): 2 of 8, six left until 11.1. The month before
    it and the months after it are months, the tint covers it whole, and no
    uplata is written. An extension keeps who made it, and of what."""
    coach = make_user("trener@test.local", is_trainer=True)
    uid = make_user("ivan@test.local", plans=("grupni",))
    set_membership(uid, "grupni", paid_on=date(2026, 12, 1), next_payment=date(2027, 1, 1), sessions_per_cycle=8)
    trained(uid, date(2026, 11, 28), date(2026, 12, 2), date(2026, 12, 9))       # the first in the month before
    at_day(monkeypatch, date(2026, 12, 10))
    assert (db.cycle_usage(uid, "grupni")["used"], db.cycle_usage(uid, "grupni")["quota"]) == (2, 8)

    m = db.extend_membership(uid, "grupni", 10, by=coach)
    assert (m.paid_on, m.next_payment, m.dospijece) == (date(2026, 12, 1), date(2027, 1, 11), date(2027, 1, 18))
    for on in (date(2026, 12, 1), date(2026, 12, 31), date(2027, 1, 1), date(2027, 1, 10)):
        assert m.cycle_bounds(on) == (date(2026, 12, 1), date(2027, 1, 11)) and m.quota_on(on) == 8, on
    assert m.cycle_bounds(date(2026, 11, 30)) == (date(2026, 11, 1), date(2026, 12, 1))
    assert m.cycle_bounds(date(2026, 10, 15)) == (date(2026, 10, 1), date(2026, 11, 1))
    assert m.cycle_bounds(date(2027, 1, 11)) == (date(2027, 1, 11), date(2027, 2, 11))
    assert m.cycle_bounds(date(2027, 3, 1)) == (date(2027, 2, 11), date(2027, 3, 11))
    assert db.cycle_usage(uid, "grupni") == {"used": 2, "quota": 8, "start": date(2026, 12, 1), "end": date(2027, 1, 11)}
    covered = db.covered_days(uid, date(2026, 11, 1), date(2027, 2, 28))
    assert (min(covered), max(covered), len(covered)) == (date(2026, 12, 1), date(2027, 1, 18), 49)
    assert db.next_cycle(m, config.today()) == (date(2027, 2, 11), date(2027, 2, 18))      # what an uplata buys now
    assert len(ledger(uid)) == 1 and len(db.payments_for(uid)) == 1
    (ext,) = extensions(uid)
    assert (ext.plan, ext.days, ext.extra_sessions, ext.created_by, ext.payment_id) == ("grupni", 10, 0, coach, ledger(uid)[0].id)
    assert ext.prior_next_payment == date(2027, 1, 1) and json.loads(ext.before)["extended"] is None
    assert (ext.voided_at, ext.voided_by) == (None, None) and ext.created_at is not None

    # the grace week and the status follow the new dates
    for day, status in ((date(2027, 1, 10), "active"), (date(2027, 1, 11), "grace"), (date(2027, 1, 18), "grace"),
                        (date(2027, 1, 19), "lapsed")):
        assert db.member_statuses([uid], day) == {uid: status}, day
    at_day(monkeypatch, date(2027, 1, 14))                                  # past the old dospijeće, his cycle still that one's
    assert db.active_plan_kinds(uid) == {"grupni"}
    assert min(db.covered_days(uid, date(2026, 11, 1), date(2027, 2, 28))) == date(2026, 12, 1)


def record_on(monkeypatch, uid: int, day: date, plan: str = "grupni", **kw) -> None:
    at_day(monkeypatch, day)
    db.record_payment(uid, plan, **kw)
    with db.session_scope() as s:                                       # recorded at noon that day
        noon = datetime(day.year, day.month, day.day, 12, tzinfo=config.TZ)
        p = s.scalar(select(Payment).where(Payment.user_id == uid, Payment.plan == plan).order_by(Payment.id.desc()).limit(1))
        p.created_at = noon
        m = s.scalar(select(Membership).where(Membership.user_id == uid, Membership.plan == plan))
        if not p.prior or not p.prior["existed"]:
            m.created_at = noon


def test_every_paid_month_stays_coloured_not_the_running_one_alone(monkeypatch):
    """The owner, of Ana's November (the night of 30.11.2026): "Why are the
    previous dates not in green?" A renewal no longer takes the colour off
    the months before it: green for each paid stretch, whenever in it he
    paid, amber for a grace week nothing paid followed, none for the gap
    after it. Ana as production has her: grupni paid on 3.9. and, a gap
    later, on 27.11."""
    uid = make_user("ivan@test.local")
    year = (date(2026, 1, 1), date(2027, 12, 31))

    def stretches() -> list[tuple[str, date, date]]:
        """The coloured days as runs: (colour, first day, last day)."""
        runs: list[list] = []
        for day, colour in sorted(db.covered_days(uid, *year).items()):
            if runs and runs[-1][0] == colour and runs[-1][2] == day - timedelta(days=1):
                runs[-1][2] = day
            else:
                runs.append([colour, day, day])
        return [tuple(r) for r in runs]

    record_on(monkeypatch, uid, date(2026, 9, 3))
    record_on(monkeypatch, uid, date(2026, 11, 27))                     # a whole month passed unpaid: a fresh start
    at_day(monkeypatch, date(2026, 11, 30))
    assert stretches() == [("active", date(2026, 9, 3), date(2026, 10, 2)), ("grace", date(2026, 10, 3), date(2026, 10, 10)),
                           ("active", date(2026, 11, 27), date(2026, 12, 26)), ("grace", date(2026, 12, 27), date(2027, 1, 3))]
    record_on(monkeypatch, uid, date(2026, 12, 20))                     # early
    record_on(monkeypatch, uid, date(2027, 2, 1))                       # in the grace week
    record_on(monkeypatch, uid, date(2027, 3, 20))                      # locked out, the month still running
    at_day(monkeypatch, date(2027, 4, 1))
    assert stretches()[2:] == [("active", date(2026, 11, 27), date(2027, 3, 26)),        # four months: 27.11. to 27.3.
                               ("grace", date(2027, 3, 27), date(2027, 4, 3))]
    # one undone never was; an extension moves the end it moved, an undone one nothing
    with db.session_scope() as s:
        last = s.scalar(select(Payment).order_by(Payment.id.desc()).limit(1))
        assert last.paid_on == date(2027, 3, 20)
    db.void_last_payment(uid, "grupni", None)
    assert stretches()[2:] == [("active", date(2026, 11, 27), date(2027, 2, 26)), ("grace", date(2027, 2, 27), date(2027, 3, 6))]
    db.extend_membership(uid, "grupni", 10)
    with db.session_scope() as s:                                       # recorded that day too
        s.scalar(select(PlanExtension)).created_at = datetime(2027, 4, 1, 12, tzinfo=config.TZ)
    assert stretches()[2:] == [("active", date(2026, 11, 27), date(2027, 3, 8)), ("grace", date(2027, 3, 9), date(2027, 3, 16))]
    db.void_last_extension(uid, "grupni", None)
    assert stretches()[2][2] == date(2027, 2, 26)


def test_the_past_is_coloured_only_where_the_records_confirm_it(monkeypatch):
    """Never a guess: dates that the uplate do not add up to, a row older
    than its first recorded uplata, and a plan removed and added again keep
    their running period alone. Another member's uplate, another plan's and
    bought termini are none of it."""
    uid, ana = make_user("ivan@test.local"), make_user("ana@test.local")
    for day in (date(2026, 9, 3), date(2026, 10, 1), date(2026, 11, 1)):
        record_on(monkeypatch, uid, day)
    record_on(monkeypatch, ana, date(2026, 6, 1))
    record_on(monkeypatch, uid, date(2026, 7, 1), plan="individualni")
    at_day(monkeypatch, date(2026, 11, 10))
    year = (date(2026, 1, 1), date(2026, 12, 31))

    def grupni() -> list[tuple[date, date]] | None:
        (m,) = [m for m in db.memberships_for(uid) if m.plan == "grupni"]
        return db.paid_spans([m], year[0]).get(m.id)

    def starts() -> date:
        return min(d for d, c in db.covered_days(uid, *year).items() if c == "active" and d.month > 8)

    assert grupni() == [(date(2026, 9, 3), date(2026, 12, 3))] and starts() == date(2026, 9, 3)
    set_membership(uid, "grupni", next_payment=date(2026, 12, 5))       # set otherwise: not what the uplate say
    assert grupni() is None and starts() == date(2026, 11, 5)
    set_membership(uid, "grupni", next_payment=date(2026, 12, 3))
    with db.session_scope() as s:                                       # older than its first recorded uplata
        s.scalar(select(Membership).where(Membership.user_id == uid, Membership.plan == "grupni")).created_at = \
            datetime(2026, 8, 1, 12, tzinfo=config.TZ)
    assert grupni() is None and starts() == date(2026, 11, 3)
    db.remove_membership(uid, "grupni")                                 # removed and added again
    record_on(monkeypatch, uid, date(2026, 11, 8))
    at_day(monkeypatch, date(2026, 11, 10))
    assert grupni() == [(date(2026, 11, 8), date(2026, 12, 8))] and starts() == date(2026, 11, 8)


def test_the_past_costs_no_query_where_none_of_it_shows(monkeypatch):
    from sqlalchemy import event
    uid = make_user("ivan@test.local")
    record_on(monkeypatch, uid, date(2026, 9, 3))
    record_on(monkeypatch, uid, date(2026, 10, 1))
    at_day(monkeypatch, date(2026, 10, 10))
    rows, n = db.memberships_for(uid), [0]
    count = lambda *a, **k: n.__setitem__(0, n[0] + 1)                                     # noqa: E731
    event.listen(db.engine, "before_cursor_execute", count)
    try:
        assert db.paid_spans(rows, date(2026, 10, 5)) == {} and db.paid_spans([], date(2020, 1, 1)) == {} and n[0] == 0
        assert len(db.paid_spans(rows, date(2026, 9, 1))) == 1 and n[0] == 2
    finally:
        event.remove(db.engine, "before_cursor_execute", count)


def test_trainings_staff_add_count_in_the_extended_cycle_alone(monkeypatch):
    """`extra` adds trainings to the one cycle an extension lengthens (8 and
    2: 10), never to the one before it or the next, nor to a plan without a
    paket. Every reader of the paket takes the sum: the count, the booking's
    refusal (which names it), a training staff add outside a termin."""
    uid = make_user("ivan@test.local", plans=("grupni", "individualni"))
    today = config.today()
    due = today + timedelta(days=12)
    set_membership(uid, "grupni", next_payment=due, sessions_per_cycle=2)
    start = sub_month(due)
    trained(uid, today - timedelta(days=1), today - timedelta(days=2))
    sids = [db.add_oneoff_session("Trening", datetime.now(config.TZ) + timedelta(days=k), 60, 8, None) for k in (1, 2, 3)]
    with pytest.raises(db.BookingError, match="Iskoristio/la si svih 2 treninga"):
        db.book(uid, sids[0])
    m = db.extend_membership(uid, "grupni", 10, 2)
    assert m.sessions_per_cycle == 2 and (m.quota_on(start), m.quota_on(today), m.quota_on(due + timedelta(days=9))) == (4, 4, 4)
    assert m.quota_on(start - timedelta(days=1)) == 2 == m.quota_on(due + timedelta(days=10))
    assert db.cycle_usage(uid, "grupni") == {"used": 2, "quota": 4, "start": start, "end": due + timedelta(days=10)}
    db.book(uid, sids[0])
    db.add_gym_outside(uid, today, plan="grupni")                           # the fourth, staff's
    with pytest.raises(db.BookingError, match="Iskoristio/la si svih 4 treninga"):
        db.book(uid, sids[1])
    with pytest.raises(db.BookingError):
        db.add_gym_outside(uid, today, plan="grupni")
    assert db.cycle_usage(uid, "grupni")["used"] == 4
    m = db.extend_membership(uid, "individualni", 5, 3)                     # no paket: no trainings to add
    assert m.quota_on(today) is None and m.extended_on(today)[1:] == (5, 0) and extensions(uid)[-1].extra_sessions == 0


def test_an_extended_plan_books_up_to_its_new_dospijece():
    """A termin after the old dospijeće is refused, after the extension it
    is booked, and one past the new one is refused still."""
    uid = make_user("ivan@test.local", plans=("grupni",))
    today = config.today()
    set_membership(uid, "grupni", next_payment=today - timedelta(days=5))   # dospijeće in two days
    near, far = (db.add_oneoff_session("Trening", datetime.now(config.TZ) + timedelta(days=k), 60, 8, None) for k in (4, 7))
    last = db.booking_window(today)[1]
    for sid in (near, far):
        with pytest.raises(db.BookingError, match="Uplata najkasnije do"):
            db.book(uid, sid)
    m = db.extend_membership(uid, "grupni", 3)
    assert m.dospijece == today + timedelta(days=5) <= last
    db.book(uid, near)
    with pytest.raises(db.BookingError, match="Uplata najkasnije do"):
        db.book(uid, far)
    assert db.user_booking_ids(uid, [near, far]) == {near}


def test_extensions_add_up_and_a_month_paid_ahead_moves_whole(monkeypatch):
    """A second extension of the same cycle adds its days and its trainings
    to the first's; one of the next cycle is that cycle's own. A member who
    paid ahead: the cycle that holds today is the longer one, the month
    after it moves on by the same days (20 typed are 20, whatever the
    months' lengths: 15.1. and 15.2. become 4.2. and 7.3.), each with its
    own paket. An uplata after an extension buys the month from the new due
    date and leaves the longer cycle as it is."""
    uid = make_user("ivan@test.local", plans=("grupni",))
    set_membership(uid, "grupni", paid_on=date(2026, 12, 15), next_payment=date(2027, 1, 15), sessions_per_cycle=8)
    trained(uid, date(2026, 12, 16), date(2027, 1, 10))
    at_day(monkeypatch, date(2027, 1, 12))
    db.record_payment(uid, "grupni", sessions_per_cycle=8)                  # paid ahead: 15.2.
    m = db.extend_membership(uid, "grupni", 20, 1)
    assert m.next_payment == date(2027, 3, 7)                               # 15.2. + 20 days, not a month from 4.2.
    assert m.cycle_bounds(date(2027, 1, 12)) == (date(2026, 12, 15), date(2027, 2, 4))
    assert m.cycle_bounds(date(2027, 2, 4)) == (date(2027, 2, 4), date(2027, 3, 7))
    assert m.cycle_bounds(date(2027, 3, 7)) == (date(2027, 3, 7), date(2027, 4, 7))
    assert [m.quota_on(d) for d in (date(2026, 12, 14), date(2027, 2, 3), date(2027, 2, 4), date(2027, 3, 8))] == [8, 9, 8, 8]
    assert db.cycle_usage(uid, "grupni") == {"used": 2, "quota": 9, "start": date(2026, 12, 15), "end": date(2027, 2, 4)}

    at_day(monkeypatch, date(2027, 2, 1))                                   # the same cycle again
    m = db.extend_membership(uid, "grupni", 3, 2)
    assert m.next_payment == date(2027, 3, 10) and m.extended_on(date(2027, 2, 1))[1:] == (23, 3)
    assert m.cycle_bounds(date(2027, 2, 6)) == (date(2026, 12, 15), date(2027, 2, 7)) and m.quota_on(date(2027, 2, 6)) == 11
    db.record_payment(uid, "grupni", sessions_per_cycle=12)                 # an uplata: the month from the new due date
    m = plan_of(uid)
    assert m.next_payment == date(2027, 4, 10) and m.cycle_bounds(date(2027, 3, 10)) == (date(2027, 3, 10), date(2027, 4, 10))
    assert m.cycle_bounds(date(2027, 2, 1)) == (date(2026, 12, 15), date(2027, 2, 7)) and m.quota_on(date(2027, 2, 1)) == 15

    at_day(monkeypatch, date(2027, 2, 20))                                  # the next cycle, extended in its turn
    m = db.extend_membership(uid, "grupni", 4)
    assert m.next_payment == date(2027, 4, 14) and m.extended_on(date(2027, 2, 20))[1:] == (4, 0)
    assert m.cycle_bounds(date(2027, 2, 20)) == (date(2027, 2, 7), date(2027, 3, 14))
    assert m.cycle_bounds(date(2027, 3, 14)) == (date(2027, 3, 14), date(2027, 4, 14))


@pytest.mark.parametrize("late, runs", [(3, True), (10, True), (40, False)])
def test_a_plan_due_or_lapsed_is_extended_from_its_own_dates(monkeypatch, late, runs):
    """"At any given time": in the grace week (3 days past the due date), a
    lapsed plan (10: 15 days bring it back) and one lapsed long ago (40:
    they do not reach today, the dates move all the same). The cycle
    extended is the last one paid, so its trainings are still its. An
    uplata after a whole month unpaid starts afresh and drops the
    extension: its boundaries are not the plan's any more."""
    uid = make_user("ivan@test.local", plans=("grupni",))
    today, due = date(2027, 3, 20), date(2027, 3, 20) - timedelta(days=late)
    set_membership(uid, "grupni", next_payment=due, sessions_per_cycle=8)
    trained(uid, sub_month(due), due - timedelta(days=1))
    at_day(monkeypatch, today)
    m = db.extend_membership(uid, "grupni", 15, 1)
    assert m.next_payment == due + timedelta(days=15) and (db.active_plan_kinds(uid) == {"grupni"}) == runs
    inside = m.last_paid_day(today)
    assert m.cycle_bounds(inside) == (sub_month(due), due + timedelta(days=15)) and m.extended_on(inside)[1:] == (15, 1)
    assert db.cycle_usage(uid, "grupni", inside)["used"] == 2
    at_day(monkeypatch, add_month(m.next_payment))                          # a whole month unpaid
    m = db.record_payment(uid, "grupni", sessions_per_cycle=8)
    assert (m.extended, m.next_payment) == (None, add_month(config.today()))
    assert m.quota_on(config.today()) == 8 and m.extended_on(inside) is None


def test_an_extension_out_of_range_or_of_no_plan_changes_nothing():
    """1 to 180 days, 0 to 16 trainings, of a plan he holds; else the
    sentence, and neither the membership nor a row of the record changes.
    What a membership's `extended` cannot be read from is no extension."""
    uid = make_user("ivan@test.local", plans=("grupni",))
    set_membership(uid, "grupni", sessions_per_cycle=8)
    was = (state(uid, "grupni"), plan_of(uid).extended)
    for days, extra in ((0, 0), (-1, 0), (db.EXTEND_MAX_DAYS + 1, 0), (5, -1), (5, db.EXTEND_MAX_EXTRA + 1)):
        with pytest.raises(db.BookingError, match="^Upiši od 1 do 180 dana i od 0 do 16 dodatnih treninga.$"):
            db.extend_membership(uid, "grupni", days, extra)
    with pytest.raises(db.BookingError, match="^Član više nema ovu članarinu.$"):
        db.extend_membership(uid, "online", 5)
    assert (state(uid, "grupni"), plan_of(uid).extended) == was and extensions(uid) == []
    for junk in ("", "x", "[]", "{}", '{"marks": [], "days": 1, "extra": 0}', '{"marks": ["2026-01-01"], "days": 1, "extra": 0}',
                 '{"marks": ["2026-02-01", "2026-01-01"], "days": 1, "extra": 0}', '{"marks": ["x", "y"], "days": 1, "extra": 0}'):
        m = Membership(next_payment=date(2027, 1, 1), sessions_per_cycle=8, extended=junk)
        assert m.extension is None and m.cycle_bounds(date(2026, 12, 5)) == (date(2026, 12, 1), date(2027, 1, 1)), junk


def test_the_undos_come_off_in_the_order_the_changes_went_on():
    """One undo a plan, of its newest change (db.undoable), an uplata or an
    extension: an extension undone puts back the dates, the cycles and the
    trainings of before it; while it stands the uplata under it is refused
    (its `before` is from before the extension, which would be lost); once
    an uplata is recorded on top the extension is refused, until that
    uplata is undone, which brings the extended plan back as it was. A
    row that is not the newest, a plan removed, a plan never extended:
    refused, nothing changed. Bookings stay."""
    coach = make_user("trener@test.local", is_trainer=True)
    uid = make_user("ivan@test.local")
    db.record_payment(uid, "grupni", sessions_per_cycle=8)
    due = plan_of(uid).next_payment

    def now() -> tuple:
        m = plan_of(uid)
        return m.next_payment, m.sessions_per_cycle, m.extension

    paid = now()
    db.extend_membership(uid, "grupni", 10, 2, by=coach)
    first = now()
    db.extend_membership(uid, "grupni", 5, by=coach)
    second = now()
    assert paid == (due, 8, None) and first[2][1:] == (10, 2) and second[2][1:] == (15, 2)
    assert second[0] == due + timedelta(days=15)
    one, two = extensions(uid)
    key = (uid, "grupni")
    assert db.undoable([uid])[key].id == two.id and isinstance(db.undoable([uid])[key], PlanExtension)
    assert db.voidable_payments([uid]) == {}                                # the uplata is under them
    with pytest.raises(db.BookingError, match="prvo poništi produljenje"):
        db.void_last_payment(uid, "grupni", coach, payment_id=ledger(uid)[0].id)
    with pytest.raises(db.BookingError, match="^Nema produljenja koje se može poništiti.$"):
        db.void_last_extension(uid, "grupni", coach, extension_id=one.id)   # not the newest
    assert now() == second

    db.record_payment(uid, "grupni", sessions_per_cycle=12)                 # a renewal on top
    top = now()
    assert top[0] == add_month(second[0]) and top[2] == second[2]
    assert isinstance(db.undoable([uid])[key], Payment) and db.voidable_payments([uid])[key].id == ledger(uid)[-1].id
    with pytest.raises(db.BookingError, match="^Nema produljenja koje se može poništiti.$"):
        db.void_last_extension(uid, "grupni", coach, extension_id=two.id)
    assert now() == top
    db.void_last_payment(uid, "grupni", coach)
    assert now() == second                                                  # extended as it was, its trainings too

    sid = db.add_oneoff_session("Trening", datetime.now(config.TZ) + timedelta(days=1), 60, 8, None)
    db.book(uid, sid)
    ext, m = db.void_last_extension(uid, "grupni", coach, extension_id=two.id)
    assert now() == first and (ext.id, ext.voided_by, m.next_payment) == (two.id, coach, first[0]) and ext.voided_at
    ext, _ = db.void_last_extension(uid, "grupni", coach)
    assert now() == paid and ext.id == one.id and db.user_booking_ids(uid, [sid]) == {sid}
    with pytest.raises(db.BookingError):
        db.void_last_extension(uid, "grupni", coach)
    assert db.voidable_payments([uid])[key].id == ledger(uid)[0].id         # the uplata is the newest again

    db.extend_membership(uid, "grupni", 4)
    assert db.remove_membership(uid, "grupni")                              # "Ukloni": nothing to undo
    for undo in (db.void_last_extension, db.void_last_payment):
        with pytest.raises(db.BookingError):
            undo(uid, "grupni", coach)
    db.record_payment(uid, "grupni")                                        # held again: its uplata is the newest
    assert isinstance(db.undoable([uid])[key], Payment)
    with pytest.raises(db.BookingError):
        db.void_last_extension(uid, "grupni", coach)
    assert now()[2] is None and [bool(e.voided_at) for e in extensions(uid)] == [True, True, False]


def test_an_uplata_from_before_the_extensions_is_undone_as_before():
    """A `before` written until 30.11.2026 names no `extended`: undone, the
    plan goes back to its dates with none."""
    uid = make_user("ivan@test.local", plans=("grupni",))
    first = state(uid, "grupni")
    db.record_payment(uid, "grupni")
    with db.session_scope() as s:
        p = s.get(Payment, ledger(uid)[-1].id)
        p.before = json.dumps({k: v for k, v in json.loads(p.before).items() if k != "extended"})
    db.void_last_payment(uid, "grupni", None)
    assert state(uid, "grupni") == first and plan_of(uid).extended is None


def test_extensions_and_uplate_at_once_take_turns():
    """Under the member's row, as the uplate: two extensions at once both
    count (7 and 5: 12 days, two rows); one and an uplata end in one order
    or the other, both kept; two undo requests at once, each naming the
    extension its page showed, undo one."""
    coach = make_user("trener@test.local", is_trainer=True)
    uid = make_user("ivan@test.local")
    db.record_payment(uid, "grupni", sessions_per_cycle=8)
    due = plan_of(uid).next_payment
    out = at_once(uid, lambda: db.extend_membership(uid, "grupni", 7), lambda: db.extend_membership(uid, "grupni", 5, 1))
    assert not [r for r in out if isinstance(r, Exception)], out
    m = plan_of(uid)
    assert m.next_payment == due + timedelta(days=12) and m.extension[1:] == (12, 1) and len(extensions(uid)) == 2

    newest = extensions(uid)[-1].id
    out = at_once(uid, lambda: db.void_last_extension(uid, "grupni", coach, extension_id=newest),
                  lambda: db.void_last_extension(uid, "grupni", coach, extension_id=newest))
    refused = [r for r in out if isinstance(r, Exception)]
    assert len(refused) == 1 and str(refused[0]) == db.NO_EXTENSION_UNDO, out
    assert [bool(e.voided_at) for e in extensions(uid)] == [False, True]
    due = plan_of(uid).next_payment
    out = at_once(uid, lambda: db.extend_membership(uid, "grupni", 3), lambda: db.record_payment(uid, "grupni"))
    assert not [r for r in out if isinstance(r, Exception)], out
    assert plan_of(uid).next_payment in (add_month(due + timedelta(days=3)), add_month(due) + timedelta(days=3))
    ext, p = extensions(uid)[-1], ledger(uid)[-1]
    assert (ext.payment_id == p.id) == (type(db.undoable([uid])[(uid, "grupni")]) is PlanExtension)


def test_the_page_extends_a_plan_says_so_and_undoes_it():
    """/clanarine: every plan's "Produlji", a pill that opens the page's one
    dialog (shown by its script alone), with what the dialog needs: its
    plan and whose, its next payment, whether it has a paket. POST
    …/produlji extends it and says by how much and until when, the search
    kept; the plan's row then says "Produljeno za …" and offers "Poništi
    produljenje" in the uplata's undo's place, asking what it undoes and
    what comes back. The member's card says it too, and its count. Refused:
    the sentence, nothing changed. A member 403, an unknown plan 400."""
    make_user("trener@test.local", is_trainer=True)
    ivan = make_user("ivan@test.local")
    db.record_payment(ivan, "grupni", sessions_per_cycle=8)
    db.record_payment(ivan, "online", tier="pro")
    today, due = config.today(), plan_of(ivan).next_payment
    t, member = client_for("trener@test.local"), client_for("ivan@test.local")

    def pills() -> list[dict]:
        html = member_card(t.get("/clanarine").text, "ivan@test.local")
        return [{k: unescape(v) for k, v in re.findall(r'([\w-]+)="([^"]*)"', tag)}
                for tag in re.findall(r"<button[^>]*data-extend[^>]*>", html)]

    page = t.get("/clanarine").text
    assert page.count('<dialog id="extDlg"') == 1 and all("data-extend hidden" in tag for tag in
                                                          re.findall(r"<button[^>]*data-extend[^>]*>", page))
    assert [(b["data-action"], b["data-plan"], b["data-label"], b["data-who"], b["data-next"], b["data-paket"], b["aria-label"])
            for b in pills()] == [
        (f"/clanarine/{ivan}/produlji", "grupni", "Grupni trening", "ivan Test", due.isoformat(), "1",
         "Produlji: Grupni trening, ivan Test"),
        (f"/clanarine/{ivan}/produlji", "online", "Online trening", "ivan Test", plan_of(ivan, "online").next_payment.isoformat(),
         "0", "Produlji: Online trening, ivan Test")]
    assert "Produljeno za" not in member_card(page, "ivan@test.local")
    assert "Produljeno za" not in text(member.get("/moja-clanarina").text)

    def extend(client=t, **data):
        return client.post(f"/clanarine/{ivan}/produlji", data=data, follow_redirects=False,
                           headers={"referer": "http://testserver/clanarine?q=ivan"})

    new = due + timedelta(days=10)
    r = extend(plan="grupni", days="10", extra="2")
    assert r.status_code == 303 and unquote(r.headers["location"]) == (
        f"/clanarine?q=ivan&ok=Grupni trening: produljeno za 10 dana i 2 treninga — vrijedi do {new:{D}}, "
        f"sljedeća uplata najkasnije do {new + timedelta(days=7):{D}}")
    assert (plan_of(ivan).next_payment, pills()[0]["data-next"]) == (new, new.isoformat())
    r = extend(plan="online", days="1", extra="5")                          # no paket: its days alone
    assert "Online trening: produljeno za 1 dan — vrijedi do " in unquote(r.headers["location"])
    html = member_card(t.get("/clanarine").text, "ivan@test.local")
    assert re.findall(r'<div class="hint next-cycle">(Produljeno[^<]+)</div>', html) == \
        ["Produljeno za 10 dana i 2 treninga", "Produljeno za 1 dan"]
    undo = [f for f in forms_of(html) if "ponisti" in f["action"]]
    ids = {e.plan: str(e.id) for e in extensions(ivan)}
    assert [(f["action"], f["hidden"], f["buttons"]) for f in undo] == [
        (f"/clanarine/{ivan}/ponisti-produljenje", {"plan": plan, "extension": ids[plan]}, ["Poništi produljenje"])
        for plan in ("grupni", "online")]
    assert (undo[0]["data-confirm-title"], undo[0]["data-confirm"], undo[0]["data-confirm-cta"]) == (
        "Poništiti produljenje?", f"Grupni trening za ivan Test — produljenje za 10 dana i 2 treninga, upisano {today:{D}} "
        f"Članarina se vraća na: vrijedi do {due:{D}}, sljedeća uplata najkasnije do {due + timedelta(days=7):{D}}",
        "Poništi produljenje")
    mine = member.get("/moja-clanarina").text
    grupni, online = text(card(mine, "grupni")), text(card(mine, "online"))
    assert f"Sljedeća uplata najkasnije do {new + timedelta(days=7):{D}}" in grupni and f"Vrijedi do {new:{D}}" in grupni
    assert "Produljeno za 10 dana i 2 treninga" in grupni and "Iskorišteno 0 od 10 u ovom ciklusu" in grupni
    assert "Paket 8 treninga mjesečno" in grupni and "Produljeno za 1 dan" in online

    was = (state(ivan, "grupni"), plan_of(ivan).extended)
    for data in ({"days": ""}, {"days": "0"}, {"days": "181"}, {"days": "-3"}, {"days": "1.5"}, {"days": "²"},
                 {"days": "99999999"}, {"days": "5", "extra": "17"}, {"days": "5", "extra": "x"}):
        r = extend(plan="grupni", **data)
        assert unquote(r.headers["location"]) == \
            "/clanarine?q=ivan&error=Upiši od 1 do 180 dana i od 0 do 16 dodatnih treninga.", data
    assert "error=Član više nema ovu članarinu." in unquote(extend(plan="prehrana", days="5").headers["location"])
    assert extend(plan="bogus", days="5").status_code == 400 == extend(t, plan="x", days="5").status_code
    assert extend(member, plan="grupni", days="5").status_code == 403
    r = member.post(f"/clanarine/{ivan}/ponisti-produljenje", data={"plan": "grupni"}, follow_redirects=False)
    assert r.status_code == 403 and (state(ivan, "grupni"), plan_of(ivan).extended) == was

    r = t.post(f"/clanarine/{ivan}/ponisti", data={"plan": "grupni", "payment": str(ledger(ivan)[0].id)}, follow_redirects=False)
    assert unquote(r.headers["location"]) == "/clanarine?error=Nakon te uplate članarina je produljena — prvo poništi produljenje."
    r = t.post(f"/clanarine/{ivan}/ponisti-produljenje", data=undo[0]["hidden"], follow_redirects=False)
    assert unquote(r.headers["location"]) == (
        f"/clanarine?ok=Grupni trening: produljenje za 10 dana i 2 treninga je poništeno — vrijedi do {due:{D}}, "
        f"sljedeća uplata najkasnije do {due + timedelta(days=7):{D}}")
    r = t.post(f"/clanarine/{ivan}/ponisti-produljenje", data=undo[0]["hidden"], follow_redirects=False)
    assert unquote(r.headers["location"]) == "/clanarine?error=Nema produljenja koje se može poništiti."
    assert t.post(f"/clanarine/{ivan}/ponisti-produljenje", data={"plan": "bogus"}, follow_redirects=False).status_code == 400
    html = member_card(t.get("/clanarine").text, "ivan@test.local")
    assert [f["buttons"] for f in forms_of(html) if "ponisti" in f["action"]] == [["Poništi zadnju uplatu"], ["Poništi produljenje"]]
    grupni = text(card(member.get("/moja-clanarina").text, "grupni"))
    assert "Produljeno" not in grupni and "Iskorišteno 0 od 8 u ovom ciklusu" in grupni


def test_no_page_names_gotovina_or_kartica_while_card_payments_are_off():
    """"There shouldnt be for now any mention of 'gotovina' or 'kartica',
    especially for users with the gym programme. Only Amir activates their
    subscritpion in the app on the trenutne članarine tab." What a member,
    a guest and staff read of the plans and the uplate, in every state of a
    plan (running, due, lapsed, none; one that still carries a Stripe
    subscription from a test, which renews nothing while Stripe is off),
    names neither, however the uplate in the ledger were recorded, nor
    does a text of the registry outside the card payments' own."""
    make_user("trener@test.local", is_trainer=True)
    ivan, ana = make_user("ivan@test.local"), make_user("ana@test.local", plans=("grupni", "individualni"))
    make_user("sara@test.local")
    for method in ("gotovina", "kartica", "dvorana"):
        db.record_payment(ivan, "grupni", method)
    db.record_payment(ivan, "online", "stripe", stripe_invoice_id="in_1", stripe_subscription_id="sub_1")
    today = config.today()
    set_membership(ana, "grupni", next_payment=today - timedelta(days=2))
    set_membership(ana, "individualni", next_payment=today - timedelta(days=60))
    words = re.compile(r"gotovin|karticom|na karticu|\bkartica\b", re.I)

    def said(page: str) -> str:
        body = re.sub(r"(?s)<!--.*?-->|<style.*?</style>|<script.*?</script>", " ", page)
        return unescape(re.sub(r"<[^>]+>", " ", body))

    for email, paths in (("ivan@test.local", ("/moja-clanarina", "/raspored", "/treninzi")),
                         ("ana@test.local", ("/moja-clanarina", "/raspored", "/treninzi")),
                         ("sara@test.local", ("/moja-clanarina", "/raspored", "/treninzi")),
                         ("trener@test.local", ("/clanarine", "/statistika", "/moja-clanarina", "/tekstovi", "/korisnici"))):
        c = client_for(email)
        for path in paths:
            page = c.get(path).text
            found = words.findall(said(page))
            if path == "/tekstovi":                                         # a slot's label: a tab ("kartica u prozoru")
                found = [w for w in found if w != "kartica"]
            assert not found, (email, path, found)
            assert 'name="method"' not in page, (email, path)
    g = text(card(client_for("ivan@test.local").get("/moja-clanarina").text, "online"))
    assert "Pretplata" not in g and "Članarina vrijedi do" in g             # a plan as any other
    assert not [k for k, s in copy.SLOTS.items() if isinstance(s, copy.Slot) and k not in copy.CARD_TEXTS
                and words.search(s.default)]


# ---------- the day's migration ----------

def test_the_migration_gives_the_reformer_its_termini_and_adds_the_extensions():
    """c4e8b1d7a290, run on qmt_test as production was before it: the weekly
    slots and the termini the trainer had entered as REFORMER, whatever type
    each was given (individualni, two of them grupni), are reformer's, their
    titles his; the "Individualni trening" for one saved as grupni is
    individualni, its slot and its termini ahead that nobody booked (a past
    one and a booked one keep their type), a group class is left alone.
    memberships.extended, plan_extensions and the uplata's default as the
    models have them; every row's method as it was recorded. The one edited
    text that names a way of paying goes, and with another edit it stays;
    "Spol"'s line goes. Downgrade takes all of it back but what was not
    kept, and a second upgrade runs."""
    from alembic.autogenerate import compare_metadata

    mig = _migration("c4e8b1d7a290_reformer_extensions.py")
    assert (mig.revision, mig.down_revision) == ("c4e8b1d7a290", "7f2c9e4b1a63")
    ivan = make_user("ivan@test.local")
    db.record_payment(ivan, "grupni", "gotovina"); db.record_payment(ivan, "grupni", "kartica")
    soon, past = datetime.now(config.TZ) + timedelta(days=2), datetime.now(config.TZ) - timedelta(days=5)
    slots = {name: db.add_template(title, 0, 420, 60, places, None, kind=kind) for name, title, places, kind in (
        ("ref_a", "REFORMER", 1, "individualni"), ("ref_b", "Reformer 1:1", 1, "grupni"), ("group", "Grupni trening", 8, "grupni"),
        ("wrong", "Individualni trening", 1, "grupni"), ("right", "Individualni trening", 1, "individualni"))}
    termini = {name: db.add_oneoff_session(title, at, 60, places, None, kind=kind) for name, title, at, places, kind in (
        ("ref_a", "REFORMER", soon, 1, "individualni"), ("ref_b", "REFORMER", past, 1, "grupni"),
        ("group", "Grupni trening", soon, 8, "grupni"), ("wrong", "Individualni trening", soon, 1, "grupni"),
        ("gone", "Individualni trening", past, 1, "grupni"), ("taken", "Individualni trening", soon, 1, "grupni"))}
    with db.session_scope() as s:
        s.add(Booking(user_id=ivan, session_id=termini["taken"]))
    db.set_copy("clanarina.none.text", "Za upis se javi treneru u dvorani — plaćanje na račun ili karticom.", None)
    db.set_copy("clanarina.status.where", "— na recepciji.", None)
    with db.engine.begin() as conn:                                          # the tables as before the revision
        for table in ("session_templates", "training_sessions"):             # (a group's with a number too, until a3f7c1e9d584)
            conn.execute(sa_text(f"ALTER TABLE {table} DROP CONSTRAINT ck_{table}_capacity"))
            conn.execute(sa_text(f"UPDATE {table} SET capacity = CASE WHEN title = 'Grupni trening' THEN 8 ELSE 1 END"))
        conn.execute(sa_text("INSERT INTO site_copy (key, text) VALUES ('profil.form.sex_hint', '')"))
        conn.execute(sa_text("DROP TABLE plan_extensions"))
        conn.execute(sa_text("ALTER TABLE memberships DROP COLUMN extended"))
        conn.execute(sa_text("ALTER TABLE payments ALTER COLUMN method SET DEFAULT 'gotovina'"))
        conn.execute(sa_text("ALTER TABLE gym_trainings DROP CONSTRAINT ck_gym_trainings_plan"))
        conn.execute(sa_text("ALTER TABLE gym_trainings ADD CONSTRAINT ck_gym_trainings_plan CHECK (plan IN "
                             "('grupni', 'individualni', 'poluindividualni', 'rehabilitacija'))"))

    def kinds() -> tuple[dict, dict]:
        with db.session_scope() as s:
            return ({n: s.get(SessionTemplate, i).kind for n, i in slots.items()},
                    {n: s.get(TrainingSession, i).kind for n, i in termini.items()})

    def method_default() -> str:
        return next(c["default"] for c in sa_inspect(db.engine).get_columns("payments") if c["name"] == "method")

    _run(mig.upgrade)
    with db.engine.connect() as conn:
        diffs = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert [d for d in diffs if re.search("plan_extensions|extended|ck_gym_trainings_plan", repr(d))] == []
    assert kinds() == ({"ref_a": "reformer", "ref_b": "reformer", "group": "grupni", "wrong": "individualni", "right": "individualni"},
                       {"ref_a": "reformer", "ref_b": "reformer", "group": "grupni", "wrong": "individualni",
                        "gone": "grupni", "taken": "grupni"})
    with db.session_scope() as s:
        assert s.get(SessionTemplate, slots["ref_b"]).title == "Reformer 1:1"
    assert [p.method for p in ledger(ivan)] == ["gotovina", "kartica"] and "dvorana" in method_default()
    assert db.copy_texts() == {"clanarina.status.where": "— na recepciji."}
    assert plan_of(ivan).extended is None and extensions(ivan) == []
    made = db.add_gym_outside(ivan, config.today(), plan=None)
    with db.engine.begin() as conn:                                          # the CHECK admits the new type
        conn.execute(sa_text("UPDATE gym_trainings SET plan = 'reformer' WHERE id = :i"), {"i": made})
    db.record_payment(ivan, "reformer"); db.record_payment(ivan, "individualni")
    db.extend_membership(ivan, "grupni", 5)

    _run(mig.downgrade)
    assert not sa_inspect(db.engine).has_table("plan_extensions")
    assert "extended" not in {c["name"] for c in sa_inspect(db.engine).get_columns("memberships")}
    assert "reformer" not in {*kinds()[0].values(), *kinds()[1].values()} and kinds()[0]["ref_a"] == "individualni"
    with db.engine.connect() as conn:
        assert conn.execute(sa_text("SELECT plan FROM memberships ORDER BY plan")).scalars().all() == ["grupni", "individualni"]
        assert conn.execute(sa_text("SELECT plan, method FROM payments ORDER BY id")).all() == [
            ("grupni", "gotovina"), ("grupni", "kartica"), ("individualni", "gotovina"), ("individualni", "gotovina")]
        assert conn.execute(sa_text("SELECT plan FROM gym_trainings")).scalars().all() == ["individualni"]
    assert "gotovina" in method_default()
    _run(mig.upgrade)
    assert sa_inspect(db.engine).has_table("plan_extensions") and kinds()[0]["ref_a"] == "reformer"


def test_produlji_in_a_browser(server):
    """"Produlji" on a phone (390, 360px, touch) and a desktop (1280px), in
    both themes: the pill opens the dialog for its own plan, with 7 days and
    no training added, its line saying where the dates land; a plan without
    a paket has no field for trainings. As they are typed the line follows
    (a month's end crossed, the trainings said), and a number out of range
    changes nothing and is not sent. "Odustani", Escape and the backdrop
    close it with nothing sent. Sent, the plan moves by the days typed and
    the page says so; its undo asks and puts it back. On a phone every
    target is 32px at least, the fields 44px everywhere; nothing is past
    the dialog or the page."""
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright

    make_user("trener@test.local", is_trainer=True)
    ivan = make_user("ivan@test.local")
    db.update_profile(ivan, "Aleksandra Magdalena", "Vukovićević Horvatović", date(1990, 1, 1), "")
    db.record_payment(ivan, "grupni", sessions_per_cycle=8)
    db.record_payment(ivan, "poluindividualni")
    problems, errors = [], []

    def check(ok: bool, what: str) -> None:
        if not ok:
            problems.append(what)

    SEEN = r"""() => { const d = document.getElementById('extDlg'), r = d.getBoundingClientRect();
      const shown = e => e.getBoundingClientRect().height > 0;
      const els = [...d.querySelectorAll('button, input:not([type=hidden])')].filter(shown);
      return {open: d.open, what: extWhat.textContent, who: extWho.textContent, days: extDays.value, extra: extExtra.value,
        more: shown(extMore), says: extSays.textContent, plan: extPlan.value,
        small: els.filter(e => { const b = e.getBoundingClientRect(), least = e.tagName === 'INPUT' ? 44 : innerWidth < 600 ? 32 : 24;
                                 return b.height < least || b.width < least; })
                  .map(e => e.outerHTML.slice(0, 90)),
        out: [...d.querySelectorAll('*')].filter(e => shown(e) && (e.getBoundingClientRect().right > r.right + 1
                  || e.getBoundingClientRect().left < r.left - 1)).map(e => e.outerHTML.slice(0, 90)),
        fits: r.left >= 0 && r.right <= innerWidth && r.top >= 0 && r.bottom <= innerHeight,
        overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth}; }"""

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for w, theme in ((390, "dark"), (360, "light"), (1280, "dark")):
            where, phone = f"[{w}px {theme}]", w < 600
            due = plan_of(ivan).next_payment
            ctx = browser.new_context(viewport={"width": w, "height": 740}, has_touch=phone, is_mobile=phone)
            pg = ctx.new_page()
            pg.on("pageerror", lambda e, where=where: errors.append(f"{where}: {e}"))
            sent = []
            pg.on("request", lambda r: sent.append(r.url) if r.method == "POST" and "/produlji" in r.url else None)
            pg.goto(server + "/login")
            pg.evaluate("t => localStorage.setItem('qmt-theme', t)", theme)
            pg.fill("main input[name=email]", "trener@test.local"); pg.fill("main input[name=password]", "lozinka123")
            pg.click("main button[type=submit]"); pg.wait_for_load_state("networkidle")
            pg.goto(server + "/clanarine"); pg.wait_for_load_state("networkidle"); pg.evaluate("document.fonts.ready")
            pill = lambda plan: pg.locator(f'button[data-extend][data-plan="{plan}"]')
            press = lambda loc: loc.tap() if phone else loc.click()

            press(pill("poluindividualni"))
            seen = pg.evaluate(SEEN)
            semi = plan_of(ivan, "poluindividualni").next_payment + timedelta(days=7)
            # the member's words (15.12.2026): Kraj "Vrijedi do", the next payment "najkasnije do" dospijeće
            check(seen["open"] and seen["what"] == "Poluindividualni trening" and not seen["more"] and seen["days"] == "7"
                  and seen["says"] == f"Vrijedi do {semi:{D}}, sljedeća uplata najkasnije do {semi + timedelta(days=7):{D}}",
                  f"{where} a plan without a paket: {seen}")
            check(seen["fits"] and not seen["small"] and not seen["out"] and not seen["overflow"], f"{where} the dialog: {seen}")
            press(pg.locator("[data-ext-close]"))
            check(not pg.evaluate(SEEN)["open"], f"{where} Odustani")
            press(pill("grupni"))
            seen = pg.evaluate(SEEN)
            check(seen["open"] and (seen["what"], seen["plan"], seen["more"], seen["days"], seen["extra"]) ==
                  ("Grupni trening", "grupni", True, "7", "0") and seen["who"] == "Aleksandra Magdalena Vukovićević Horvatović"
                  and seen["says"].endswith(" Preostali treninzi ostaju isti."), f"{where} grupni: {seen}")
            check(seen["fits"] and not seen["small"] and not seen["out"] and not seen["overflow"], f"{where} grupni's dialog: {seen}")
            pg.keyboard.press("Escape")
            check(not pg.evaluate(SEEN)["open"], f"{where} Escape")
            press(pill("grupni"))
            new = due + timedelta(days=45)                                  # over a month's end
            pg.fill("#extDays", "45"); pg.fill("#extExtra", "1")
            line = f"Vrijedi do {new:{D}}, sljedeća uplata najkasnije do {new + timedelta(days=7):{D}} Uz preostale još 1 trening."
            check(pg.evaluate(SEEN)["says"] == line, f"{where} the line: {pg.evaluate(SEEN)['says']!r}, not {line!r}")
            pg.fill("#extDays", "500")                                      # out of range: the line stays, nothing is sent
            press(pg.locator("#extForm [type=submit]"))
            check(pg.evaluate(SEEN)["says"] == line and pg.evaluate(SEEN)["open"] and not sent, f"{where} 500 days: {sent}")
            pg.fill("#extDays", "45"); pg.fill("#extExtra", "2")
            with pg.expect_navigation():
                press(pg.locator("#extForm [type=submit]"))
            pg.wait_for_load_state("networkidle")
            flash = pg.locator(".alert.ok").inner_text()
            check(flash.startswith(f"Grupni trening: produljeno za 45 dana i 2 treninga — vrijedi do {new:{D}}")
                  and plan_of(ivan).next_payment == new and len(sent) == 1, f"{where} sent: {flash!r} {plan_of(ivan).next_payment}")
            check("Produljeno za 45 dana i 2 treninga" in pg.locator(".cl-card").first.inner_text(), f"{where} the row's line")
            press(pg.locator('form[action$="/ponisti-produljenje"] button'))
            with pg.expect_navigation():
                press(pg.locator("#confirmGo"))
            pg.wait_for_load_state("networkidle")
            check(plan_of(ivan).next_payment == due and plan_of(ivan).extended is None, f"{where} undone: {plan_of(ivan).next_payment}")
            ctx.close()
        browser.close()
    print("\n".join(problems + errors))
    assert not problems and not errors, f"{len(problems + errors)} problems, listed above"


# ---------- an uplata with its dates typed (7.12.2026) ----------
#
# The trainer: "treba mi ovlast da sve sve datume mogu rucno stavljati. Tipa
# ja ak danas stavim da osobi produzujem clanarinu automataski ide mj dana.
# A ljudi su platili 1.12 za 12. mj." /clanarine's dialog sends the uplata's
# three dates, Datum uplate, Početak and Kraj (db.record_payment's paid_on,
# start, end); left as the rule sets them, the uplata is the rule's.

DAY = timedelta(days=1)


def whole(uid: int, plan: str) -> tuple | None:
    """A membership as an uplata leaves it: state()'s, its extension's marks
    and what each uplata bought (its number and last day; `since` apart, the
    moment it was recorded), or None for a plan he does not hold."""
    m = {x.plan: x for x in db.memberships_for(uid)}.get(plan)
    return None if m is None else (*state(uid, plan), m.extended, [(p.n, p.until) for p in m.bought])


def before_of(p: Payment) -> dict:
    """A payment's `before`, what each uplata bought without its `since` (a
    moment) and its `id` (its uplata's, another member's another number)."""
    was = json.loads(p.before)
    if was.get("packs"):
        was["packs"] = [{k: v for k, v in pack.items() if k not in ("since", "id")} for pack in json.loads(was["packs"])]
    return was


def member_status_of(uid: int) -> str:
    from qmt.models import member_status
    return member_status(db.memberships_for(uid), config.today())


def test_the_uplata_migration_adds_the_period_and_takes_it_away():
    """b981ce74a23b, run on qmt_test as before it (payments with neither
    column, two uplate in it): period_start and period_end as the model has
    them, dates, nullable, NULL on every row there (the rule set their
    dates); downgrade drops them, the rows staying; a second upgrade makes
    them again."""
    from alembic.autogenerate import compare_metadata

    mig = _migration("b981ce74a23b_payment_periods.py")
    assert (mig.revision, mig.down_revision) == ("b981ce74a23b", "e5a9c3d1b746")
    ivan = make_user("ivan@test.local", plans=("grupni", "online"))
    with db.engine.begin() as conn:                                          # the table as before the revision
        conn.execute(sa_text("ALTER TABLE payments DROP COLUMN period_start, DROP COLUMN period_end"))
    _run(mig.upgrade)
    with db.engine.connect() as conn:
        diffs = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert [d for d in diffs if "payments" in repr(d)] == []
    cols = {c["name"]: c for c in sa_inspect(db.engine).get_columns("payments")}
    assert all(cols[name]["nullable"] and str(cols[name]["type"]) == "DATE" for name in ("period_start", "period_end"))
    with db.engine.connect() as conn:
        rows = conn.execute(sa_text("SELECT period_start, period_end FROM payments WHERE user_id = :u"), {"u": ivan}).all()
    assert [tuple(r) for r in rows] == [(None, None), (None, None)]
    _run(mig.downgrade)
    assert not {"period_start", "period_end"} & {c["name"] for c in sa_inspect(db.engine).get_columns("payments")}
    with db.engine.connect() as conn:
        assert conn.execute(sa_text("SELECT count(*) FROM payments")).scalar() == 2
    _run(mig.upgrade)
    assert {"period_start", "period_end"} <= {c["name"] for c in sa_inspect(db.engine).get_columns("payments")}


@pytest.mark.parametrize("case", ["first", "renewal", "grace", "gap", "termini"])
def test_an_uplata_left_as_the_rule_sets_it_is_the_rules_own(case):
    """The dialog's three dates left as it fills them (db.uplata_dates):
    the uplata is exactly the one with no dates, for a first uplata, a
    renewal paid early, one in the grace week, one after a gap (a fresh
    month from today) and termini: the same membership (its dates, paket,
    tier, marks, what each uplata bought), the same ledger row (its day,
    termini, way, no period), the same `before`. Two members alike, one
    with the dates and one without."""
    today = config.today()
    plan = "individualni" if case == "termini" else "grupni"
    due = {"renewal": today + 10 * DAY, "grace": today - 3 * DAY, "gap": today - 40 * DAY}.get(case)
    buys = {"slots": 5} if case == "termini" else {"sessions_per_cycle": 8}
    twins = [make_user("ivan@test.local"), make_user("ana@test.local")]
    for uid in twins:
        if case == "termini":
            db.record_payment(uid, plan, slots=3)
        elif due is not None:
            db.record_payment(uid, plan, sessions_per_cycle=12)
            set_membership(uid, plan, next_payment=due, paid_on=sub_month(due))
    plain, typed = twins
    held = {m.plan: m for m in db.memberships_for(typed)}.get(plan)
    paid, start, end = db.uplata_dates(held, plan, today)
    assert paid == today and start == (due if case in ("renewal", "grace") else today)
    db.record_payment(plain, plan, **buys)
    db.record_payment(typed, plan, **buys, paid_on=paid, start=start, end=end)
    assert whole(typed, plan) == whole(plain, plan)
    assert (plan_of(typed, plan).bought[-1].until if case == "termini" else plan_of(typed, plan).next_payment) == end
    a, b = ledger(plain)[-1], ledger(typed)[-1]
    assert (b.paid_on, b.slots, b.method, b.period_start, b.period_end) == (a.paid_on, a.slots, a.method, None, None)
    assert before_of(b) == before_of(a) and len(ledger(typed)) == len(ledger(plain))
    if case == "termini":                                                    # from now, as the rule's
        assert abs(plan_of(typed, plan).bought[-1].since - datetime.now(config.TZ)) < timedelta(minutes=1)


def test_the_page_sends_the_dates_it_offers_and_the_uplata_is_the_rules():
    """Through the route: the row's form's data-dates posted back as they
    are record what the form with no dates records (the page without its
    script), its ledger row with no period."""
    make_user("trener@test.local", is_trainer=True)
    twins = [make_user("ivan@test.local", plans=("grupni",)), make_user("ana@test.local", plans=("grupni",))]
    t = client_for("trener@test.local")
    page = t.get("/clanarine").text
    (row,) = [f for f in forms_of(member_card(page, "ana@test.local")) if f["action"].endswith("/uplata") and "data-by" in f]
    paid, start, end = row["data-dates"].split(" ")
    for uid, dates in ((twins[0], {}), (twins[1], {"paid_on": paid, "start": start, "end": end})):
        r = t.post(f"/clanarine/{uid}/uplata", data={"plan": "grupni", "sessions": "8", **dates}, follow_redirects=False)
        assert "ok=" in r.headers["location"], r.headers["location"]
    assert whole(twins[1], "grupni") == whole(twins[0], "grupni") and plan_of(twins[1]).next_payment == date.fromisoformat(end)
    assert (ledger(twins[1])[-1].period_start, ledger(twins[1])[-1].period_end) == (None, None)


def test_typed_dates_by_the_month_make_their_cycle_and_no_extension():
    """Amir's case: a member in his grace week who paid six days ago for the
    month from that day. The uplata typed so: paid_on, next_payment the
    Kraj, dospijeće a week after it; the cycle [Početak, Kraj) by
    cycle_bounds, the months on from Kraj after it, and the cycle he was in
    ending at Početak (its start where it was). The ledger keeps the day
    and the period, `before` the plan as it was. It is no extension:
    extended_on is None, the page says no "Produljeno za" and offers no
    "Poništi produljenje" (it offers the uplata's undo); a later "Produlji"
    of it works as on any cycle, and says so."""
    make_user("trener@test.local", is_trainer=True)
    uid = make_user("ivan@test.local")
    today = config.today()
    db.record_payment(uid, "grupni", sessions_per_cycle=8)
    due = today - 2 * DAY                                                   # in his grace week
    set_membership(uid, "grupni", next_payment=due, paid_on=sub_month(due))
    start = today - 6 * DAY
    end = add_month(start)
    db.record_payment(uid, "grupni", sessions_per_cycle=8, paid_on=start, start=start, end=end)
    m = plan_of(uid)
    assert (m.paid_on, m.next_payment, m.dospijece) == (start, end, end + 7 * DAY)
    assert m.cycle_bounds(today) == m.cycle_bounds(start) == m.cycle_bounds(end - DAY) == (start, end)
    assert m.cycle_bounds(end) == (end, add_month(end)) and m.cycle_bounds(start - DAY) == (sub_month(due), start)
    assert m.extended_on(today) is None and m.extension.days == 0 and m.quota_on(today) == 8
    assert member_status_of(uid) == "active" and not m.is_due(today)
    row = ledger(uid)[-1]
    assert (row.paid_on, row.period_start, row.period_end) == (start, start, end)
    assert (row.prior["next_payment"], row.prior["paid_on"]) == (due, sub_month(due))
    t = client_for("trener@test.local")
    mine = member_card(t.get("/clanarine").text, "ivan@test.local")
    assert "Produljeno za" not in mine and "/ponisti-produljenje" not in mine
    assert [f["hidden"] for f in forms_of(mine) if f["action"].endswith("/ponisti")] == \
        [{"plan": "grupni", "payment": str(row.id)}]
    m = db.extend_membership(uid, "grupni", 10)                             # "Produlji" of it: as of any cycle
    assert m.next_payment == end + 10 * DAY and m.cycle_bounds(today) == (start, end + 10 * DAY)
    assert m.extended_on(today).days == 10
    assert "Produljeno za 10 dana" in member_card(t.get("/clanarine").text, "ivan@test.local")
    db.void_last_extension(uid, "grupni", None)
    m = plan_of(uid)
    assert m.next_payment == end and m.cycle_bounds(today) == (start, end) and m.extended_on(today) is None


def test_a_renewal_with_only_its_end_typed_keeps_the_month_he_is_in():
    """Paid early, Kraj typed and Početak left (the next payment, after
    today): the cycle he is in keeps its start and its end, the paid one is
    [next payment, Kraj). An extension under way whose cycle stays whole
    keeps its days and its trainings."""
    uid = make_user("ivan@test.local")
    today = config.today()
    db.record_payment(uid, "grupni", sessions_per_cycle=8)
    due = plan_of(uid).next_payment                                         # a month on
    now = plan_of(uid).cycle_bounds(today)
    db.record_payment(uid, "grupni", sessions_per_cycle=8, end=due + 20 * DAY)
    m = plan_of(uid)
    assert m.next_payment == due + 20 * DAY and m.cycle_bounds(today) == now and m.cycle_bounds(due) == (due, due + 20 * DAY)
    assert (ledger(uid)[-1].period_start, ledger(uid)[-1].period_end) == (due, due + 20 * DAY)
    db.void_last_payment(uid, "grupni", None)
    m = db.extend_membership(uid, "grupni", 5, 2)                           # an extension under way
    extended = plan_of(uid).extension
    db.record_payment(uid, "grupni", sessions_per_cycle=8, end=m.next_payment + 25 * DAY)
    m = plan_of(uid)
    assert (m.extension.days, m.extension.extra, m.extension.marks[:2]) == (5, 2, extended.marks[:2])
    assert m.quota_on(today) == 10 and m.cycle_bounds(today) == (now[0], now[1] + 5 * DAY)


def test_the_paket_counts_over_the_typed_cycle():
    """The grupni paket over a typed cycle (_cycle_used through
    cycle_bounds): a training booked before the uplata inside its days
    counts in it, one before Početak does not, and the booking that would
    pass the paket is refused, naming the typed cycle."""
    uid = make_user("ivan@test.local")
    today = config.today()
    db.record_payment(uid, "grupni", sessions_per_cycle=2)
    due = today + 3 * DAY
    set_membership(uid, "grupni", next_payment=due, paid_on=sub_month(due))
    start = today - 2 * DAY
    trained(uid, today - DAY, start - DAY)                                  # one inside its days, one before
    db.record_payment(uid, "grupni", sessions_per_cycle=2, start=start, end=add_month(start))
    assert db.cycle_usage(uid, "grupni") == {"used": 1, "quota": 2, "start": start, "end": add_month(start)}
    sids = [db.add_oneoff_session("Trening", datetime.now(config.TZ) + timedelta(days=k), 60, 8, None) for k in (1, 2)]
    db.book(uid, sids[0])
    with pytest.raises(db.BookingError, match=re.escape(
            f"Iskoristio/la si svih 2 treninga u ciklusu {start:%-d.%-m.}–{add_month(start) - DAY:%-d.%-m.}")):
        db.book(uid, sids[1])


def test_typed_dates_that_break_a_rule_are_refused_and_change_nothing():
    """Each rule with its sentence, nothing written: Datum uplate after
    today or more than 366 days back; Početak more than 366 days back, or
    after today but for the plan's own next payment; Kraj not after
    Početak, more than 400 days after it, or before today. By termini the
    last day may be the first (one day), never before it, and Početak never
    after today. The limits themselves pass."""
    uid = make_user("ivan@test.local")
    today = config.today()
    db.record_payment(uid, "grupni")
    due = plan_of(uid).next_payment                                         # a month on: a renewal paid early
    cases = [(dict(paid_on=today + DAY), db.PAID_AHEAD),
             (dict(paid_on=today - 367 * DAY), db.PAID_TOO_OLD),
             (dict(start=today - 367 * DAY, end=today + DAY), db.START_TOO_OLD),
             (dict(start=today + DAY, end=today + 40 * DAY), db.START_AHEAD_BUT.format(f"{due:{D}}")),
             (dict(start=today, end=today), db.END_NOT_AFTER),
             (dict(start=today, end=today - DAY), db.END_NOT_AFTER),
             (dict(start=today - 10 * DAY, end=today + 391 * DAY), db.END_TOO_FAR),
             (dict(start=today - 40 * DAY, end=today - DAY), db.END_PAST)]
    was = (whole(uid, "grupni"), len(ledger(uid)))
    for kw, said in cases:
        with pytest.raises(db.BookingError) as e:
            db.record_payment(uid, "grupni", **kw)
        assert str(e.value) == said, kw
        assert (whole(uid, "grupni"), len(ledger(uid))) == was, kw
    assert db.START_AHEAD_BUT.format(f"{due:{D}}") == \
        f"Početak ne može biti nakon današnjeg dana, osim {due:{D}} (sljedeća uplata)."
    db.record_payment(uid, "grupni", start=due, end=due + 20 * DAY)         # Početak its next payment, after today
    for kw in (dict(paid_on=today - 366 * DAY, start=today - 366 * DAY, end=today + 34 * DAY),   # the limits pass
               dict(start=today - 30 * DAY, end=today)):
        db.record_payment(uid, "grupni", **kw)
    assert len(ledger(uid)) == was[1] + 3 and plan_of(uid).next_payment == today
    ana = make_user("ana@test.local")                                       # a new plan: no later Početak at all
    with pytest.raises(db.BookingError, match=f"^{db.START_AHEAD}$"):
        db.record_payment(ana, "grupni", start=today + DAY, end=today + 30 * DAY)
    with pytest.raises(db.BookingError, match=f"^{db.END_BEFORE_START}$"):
        db.record_payment(ana, "individualni", slots=2, start=today, end=today - DAY)
    with pytest.raises(db.BookingError, match=f"^{db.START_AHEAD}$"):
        db.record_payment(ana, "individualni", slots=2, start=today + DAY, end=today + 5 * DAY)
    assert db.memberships_for(ana) == [] and ledger(ana) == []
    db.record_payment(ana, "individualni", slots=2, start=today, end=today)  # one day
    assert [(p.n, p.until) for p in plan_of(ana, "individualni").bought] == [(2, today)]


def test_typed_dates_by_termini_set_their_days():
    """By termini, typed: the uplata's termini run from the start of
    Početak's day (a termin trained since then uses one) to Kraj, that day
    included; the ledger keeps the day and the period. Kraj alone typed:
    from now, as the rule's, to the day typed."""
    ana = make_user("ana@test.local")
    today = config.today()
    first = today - 3 * DAY
    trained(ana, today - DAY, kind="individualni")                          # trained before he paid
    db.record_payment(ana, "individualni", slots=4, paid_on=first, start=first, end=today + 9 * DAY)
    m = plan_of(ana, "individualni")
    (pack,) = m.bought
    assert (pack.n, pack.since, pack.until) == (4, datetime.combine(first, datetime.min.time(), tzinfo=config.TZ),
                                                today + 9 * DAY)
    assert m.slots_left(today) == 3 and not m.unpaid_uses and m.paid_on == first
    row = ledger(ana)[-1]
    assert (row.paid_on, row.slots, row.period_start, row.period_end) == (first, 4, first, today + 9 * DAY)
    db.record_payment(ana, "individualni", slots=2, end=today + 20 * DAY)
    newest = plan_of(ana, "individualni").bought[-1]
    assert abs(newest.since - datetime.now(config.TZ)) < timedelta(minutes=1) and newest.until == today + 20 * DAY
    assert (ledger(ana)[-1].period_start, ledger(ana)[-1].period_end) == (today, today + 20 * DAY)


def test_a_typed_uplata_is_undone_to_exactly_what_was():
    """"Poništi zadnju uplatu" of a typed uplata brings back exactly what was
    (its `before`, as any manual uplata's): on a new plan (it goes), on a
    running one, on an extended cycle (its marks, days and trainings), and
    of termini (what each uplata bought, to the moment)."""
    uid = make_user("ivan@test.local")
    today = config.today()
    db.record_payment(uid, "grupni", start=today - 3 * DAY, end=today + 20 * DAY, paid_on=today - 3 * DAY)
    db.void_last_payment(uid, "grupni", None)
    assert whole(uid, "grupni") is None
    db.record_payment(uid, "grupni", sessions_per_cycle=8)
    was = whole(uid, "grupni")
    db.record_payment(uid, "grupni", sessions_per_cycle=12, start=today - 2 * DAY, end=today + 15 * DAY)
    assert whole(uid, "grupni") != was
    db.void_last_payment(uid, "grupni", None)
    assert whole(uid, "grupni") == was
    db.extend_membership(uid, "grupni", 10, 2)
    was = whole(uid, "grupni")
    db.record_payment(uid, "grupni", start=today - DAY, end=today + 50 * DAY)
    assert whole(uid, "grupni") != was
    db.void_last_payment(uid, "grupni", None)
    assert whole(uid, "grupni") == was and plan_of(uid).extended_on(today).extra == 2
    ana = make_user("ana@test.local")
    db.record_payment(ana, "individualni", slots=3)
    packs = plan_of(ana, "individualni").packs
    db.record_payment(ana, "individualni", slots=2, start=today - 5 * DAY, end=today + 9 * DAY)
    db.void_last_payment(ana, "individualni", None)
    assert plan_of(ana, "individualni").packs == packs


def test_the_past_tint_replays_a_typed_uplata_by_its_dates(monkeypatch):
    """db.paid_spans: a typed uplata's stretch is its [Početak, Kraj) (what
    was paid before ends at Početak and joins it where it meets it); an
    uplata whose Datum uplate alone was typed is the rule's of the day it
    was recorded, as every row is (a gap after Kraj: a fresh month from that
    day, whatever day it says it was paid)."""
    uid = make_user("ivan@test.local")
    record_on(monkeypatch, uid, date(2026, 9, 3))                           # 3.9.–3.10.
    record_on(monkeypatch, uid, date(2026, 10, 1))                          # early: on to 3.11.
    record_on(monkeypatch, uid, date(2026, 11, 2), paid_on=date(2026, 11, 1),   # paid on 1.11. for November
              start=date(2026, 11, 1), end=date(2026, 12, 1))

    def spans(day: date):
        at_day(monkeypatch, day)
        (m,) = db.memberships_for(uid)
        return db.paid_spans([m], date(2026, 1, 1)).get(m.id)

    assert spans(date(2026, 11, 10)) == [(date(2026, 9, 3), date(2026, 12, 1))]
    record_on(monkeypatch, uid, date(2026, 11, 25), paid_on=date(2026, 11, 20))    # its day alone typed
    assert (plan_of(uid).next_payment, ledger(uid)[-1].paid_on, ledger(uid)[-1].period_start) == \
        (date(2027, 1, 1), date(2026, 11, 20), None)
    assert spans(date(2026, 11, 26)) == [(date(2026, 9, 3), date(2027, 1, 1))]
    record_on(monkeypatch, uid, date(2027, 2, 5), paid_on=date(2027, 1, 30))       # after a gap: from the 5th
    assert plan_of(uid).next_payment == date(2027, 3, 5)
    assert spans(date(2027, 2, 10)) == [(date(2026, 9, 3), date(2027, 1, 1)), (date(2027, 2, 5), date(2027, 3, 5))]


def test_the_dates_a_typed_uplata_set_are_the_ones_everything_reads():
    """Reminders, the status, dospijeće and /moja-clanarina read the
    membership's dates and need no rule of their own: a Kraj typed as today
    makes today his grace week's first day (amber, the day's push and the
    membership's reminder) and his page says the dates typed."""
    uid = make_user("ivan@test.local")
    today = config.today()
    db.record_payment(uid, "grupni", paid_on=today - 20 * DAY, start=today - 20 * DAY, end=today)
    m = plan_of(uid)
    assert (m.next_payment, m.dospijece, m.is_due(today), member_status_of(uid)) == (today, today + 7 * DAY, True, "grace")
    assert uid in [u.id for u, _ in db.memberships_entering_grace(today)]
    assert uid in [u.id for u, _ in db.memberships_expiring(7)]
    page = text(card(client_for("ivan@test.local").get("/moja-clanarina").text, "grupni"))
    for day in (today - 20 * DAY, today, today + 7 * DAY):
        assert f"{day:{D}}" in page, (day, page)


def test_stripes_path_never_takes_dates():
    """A card payment's uplata is Stripe's month: typed dates are staff's
    alone (a ValueError, nothing written)."""
    uid = make_user("ivan@test.local")
    today = config.today()
    with pytest.raises(ValueError):
        db.record_payment(uid, "grupni", "stripe", stripe_invoice_id="in_1", stripe_subscription_id="sub_1",
                          start=today, end=today + 20 * DAY)
    assert ledger(uid) == [] and db.memberships_for(uid) == []


def test_typed_uplate_at_once_take_turns():
    """Two typed uplate of one plan at once (two connections, both waiting
    on the member's row): they take turns, no error; each is checked
    against the plan the other left, the second's `before` the first's
    result, the plan the second's dates."""
    uid = make_user("ivan@test.local")
    today = config.today()
    db.record_payment(uid, "grupni")
    a, b = (today - DAY, add_month(today) + 3 * DAY), (today, add_month(today) + 9 * DAY)
    out = at_once(uid, lambda: db.record_payment(uid, "grupni", start=a[0], end=a[1]),
                  lambda: db.record_payment(uid, "grupni", start=b[0], end=b[1]))
    assert not [r for r in out if isinstance(r, Exception)], out
    first, second = ledger(uid)[1:]
    assert {(first.period_start, first.period_end), (second.period_start, second.period_end)} == {a, b}
    assert second.prior["next_payment"] == first.period_end and plan_of(uid).next_payment == second.period_end


def test_the_route_records_typed_dates_and_says_a_refusal():
    """POST /clanarine/<id>/uplata with the dialog's dates: recorded as
    typed, back with the search the page was sent from and the flash of
    what it bought; a date that breaks a rule, the rule's sentence and
    nothing recorded; a date that is no date, its own sentence."""
    make_user("trener@test.local", is_trainer=True)
    uid = make_user("ivan@test.local", plans=("grupni",))
    t = client_for("trener@test.local")
    today = config.today()
    start = today - 3 * DAY
    back = {"referer": "http://testserver/clanarine?q=ivan"}
    r = t.post(f"/clanarine/{uid}/uplata", headers=back, follow_redirects=False, data={
        "plan": "grupni", "sessions": "8", "paid_on": start.isoformat(), "start": start.isoformat(),
        "end": add_month(start).isoformat()})
    said = unquote(r.headers["location"])
    assert said.startswith("/clanarine?q=ivan&ok=Grupni trening (8 treninga/mj): uplata evidentirana — vrijedi do "
                           f"{add_month(start):{D}}, sljedeća uplata najkasnije do "), said
    assert (ledger(uid)[-1].paid_on, ledger(uid)[-1].period_start) == (start, start)
    n = len(ledger(uid))
    for data, sentence in (({"start": (today - 40 * DAY).isoformat(), "end": (today - DAY).isoformat()}, db.END_PAST),
                           ({"start": "7.12.2026"}, "Datum nije ispravan — odaberi ga u kalendaru.")):
        r = t.post(f"/clanarine/{uid}/uplata", data={"plan": "grupni", **data}, follow_redirects=False)
        assert unquote(r.headers["location"]) == f"/clanarine?error={sentence}" and len(ledger(uid)) == n
    r = t.post(f"/clanarine/{uid}/uplata", follow_redirects=False, data={
        "plan": "reformer", "slots": "3", "start": today.isoformat(), "end": (today + 5 * DAY).isoformat()})
    assert unquote(r.headers["location"]).startswith(f"/clanarine?ok=Reformer: uplata evidentirana — 3 termina do "
                                                     f"{today + 5 * DAY:{D}}")


def test_the_uplata_dialog_in_a_browser(server):
    """"Evidentiraj uplatu"'s dialog on a phone (390, 360px, touch) and a
    desktop (1280px), in both themes: a member in his grace week; the row's
    button opens the dialog for its own plan, its three fields the app's
    calendar showing the rule's dates, its line saying where they land, no
    refusal, "Evidentiraj" focused. Početak picked in its calendar (which
    opens in the dialog's flow, inside its width) moves Kraj a month after
    it and the line with it; a Kraj before today says its rule's sentence and
    "Evidentiraj" waits; Kraj picked by hand stays when Početak moves again.
    Nothing is past the dialog or the window, every target 32px at least on
    a phone. Escape closes it with nothing sent; sent (1280px), the plan
    takes the dates typed and the ledger keeps them. No page errors."""
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright

    make_user("trener@test.local", is_trainer=True)
    ivan = make_user("ivan@test.local")
    db.update_profile(ivan, "Aleksandra Magdalena", "Vukovićević Horvatović", date(1990, 1, 1), "")
    db.record_payment(ivan, "grupni", sessions_per_cycle=8)
    today = config.today()
    due = today - 2 * DAY                                                   # his grace week
    set_membership(ivan, "grupni", next_payment=due, paid_on=sub_month(due))
    start = today - 6 * DAY
    problems, errors = [], []

    def check(ok: bool, what: str) -> None:
        if not ok:
            problems.append(what)

    SEEN = r"""() => { const d = document.getElementById('uplDlg'), r = d.getBoundingClientRect();
      const shown = e => e.getBoundingClientRect().height > 0, text = id => document.getElementById(id).textContent;
      const els = [...d.querySelectorAll('button')].filter(shown);
      const pop = [...d.querySelectorAll('.dp-pop')].find(p => !p.hidden);
      return {open: d.open, what: text('uplWhat'), who: text('uplWho'), says: text('uplSays'), err: text('uplErr'),
        go: document.getElementById('uplGo').disabled, focus: document.activeElement.id,
        values: ['uplPaid', 'uplStart', 'uplEnd'].map(id => document.getElementById(id).value),
        fields: [...d.querySelectorAll('.dp-text')].map(e => e.textContent),
        small: innerWidth < 600 ? els.filter(e => e.getBoundingClientRect().height < 32).map(e => e.outerHTML.slice(0, 80)) : [],
        out: [...d.querySelectorAll('*')].filter(e => shown(e) && (e.getBoundingClientRect().right > r.right + 1
                  || e.getBoundingClientRect().left < r.left - 1)).map(e => e.outerHTML.slice(0, 90)),
        pop: pop ? [Math.round(pop.getBoundingClientRect().left - r.left), Math.round(r.right - pop.getBoundingClientRect().right)] : null,
        scroll: d.scrollWidth - d.clientWidth, fits: r.left >= 0 && r.right <= innerWidth,
        overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth}; }"""

    def pick(pg, field: str, day: date, press) -> None:
        """A day picked in a field's calendar, its month reached by its arrows."""
        press(pg.locator(f"#{field}").locator("xpath=..").locator(".dp-field"))
        pop = pg.locator(f"#{field}").locator("xpath=..").locator(".dp-pop")
        for _ in range(3):
            if pop.locator(f'.dp-day[data-day="{day.isoformat()}"]').count():
                break
            press(pop.locator('[data-dp-step="-1"]' if day < today else '[data-dp-step="1"]'))
        press(pop.locator(f'.dp-day[data-day="{day.isoformat()}"]'))

    def set_day(pg, field: str, day: date) -> None:
        """A day set as the calendar's pick sets it (its value, then input and change)."""
        pg.evaluate("([id, v]) => { const el = document.getElementById(id); el.value = v;"
                    " el.dispatchEvent(new Event('input', {bubbles: true})); el.dispatchEvent(new Event('change', {bubbles: true})); }",
                    [field, day.isoformat()])

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for w, theme in ((390, "dark"), (360, "light"), (1280, "light")):
            where, phone = f"[{w}px {theme}]", w < 600
            ctx = browser.new_context(viewport={"width": w, "height": 844 if phone else 900}, has_touch=phone, is_mobile=phone)
            pg = ctx.new_page()
            pg.on("pageerror", lambda e, where=where: errors.append(f"{where}: {e}"))
            sent = []
            pg.on("request", lambda r: sent.append(r.url) if r.method == "POST" and "/uplata" in r.url else None)
            pg.goto(server + "/login")
            pg.evaluate(f"() => {{ localStorage.setItem('qmt-theme', '{theme}'); localStorage.setItem('qmt-a2hs', 'installed'); }}")
            pg.fill("main input[name=email]", "trener@test.local"); pg.fill("main input[name=password]", "lozinka123")
            pg.click("main button[type=submit]"); pg.wait_for_load_state("networkidle")
            pg.goto(server + "/clanarine"); pg.wait_for_load_state("networkidle"); pg.evaluate("document.fonts.ready")
            press = (lambda loc: loc.tap()) if phone else (lambda loc: loc.click())
            press(pg.locator(f'form.cl-pay[action="/clanarine/{ivan}/uplata"] button[type=submit]'))
            seen = pg.evaluate(SEEN)
            rule = db.uplata_dates(plan_of(ivan), "grupni", today)
            # since 9.12.2026 a fourth field, "Sljedeća uplata": Kraj itself for a plan without days after it
            check(seen["open"] and (seen["what"], seen["who"]) == ("Grupni trening", "Aleksandra Magdalena Vukovićević Horvatović")
                  and seen["values"] == [d.isoformat() for d in rule]
                  and seen["fields"] == [f"{d:{D}}" for d in rule] + [f"{rule[2]:{D}}"]
                  and seen["says"] == f"Uplata produljuje do {rule[2]:{D}} (sljedeća uplata najkasnije do {rule[2] + 7 * DAY:{D}})"
                  and not seen["err"] and not seen["go"] and seen["focus"] == "uplGo" and not sent, f"{where} opened: {seen}")
            check(seen["fits"] and not seen["small"] and not seen["out"] and seen["scroll"] <= 0 and not seen["overflow"],
                  f"{where} the dialog: {seen}")
            pick(pg, "uplStart", start, press)
            seen = pg.evaluate(SEEN)
            check(seen["values"][1:] == [start.isoformat(), add_month(start).isoformat()]
                  and seen["says"] == f"Uplata produljuje do {add_month(start):{D}} (sljedeća uplata najkasnije do {add_month(start) + 7 * DAY:{D}})"
                  and not seen["err"] and not seen["go"], f"{where} Početak picked: {seen}")
            press(pg.locator("#uplEnd").locator("xpath=..").locator(".dp-field"))         # its calendar in the dialog's flow
            seen = pg.evaluate(SEEN)
            check(seen["pop"] is not None and min(seen["pop"]) >= 0 and not seen["out"] and seen["scroll"] <= 0,
                  f"{where} the calendar in the dialog: {seen['pop']} {seen['out']}")
            pg.keyboard.press("Escape")                                                  # the calendar shuts, the dialog stays
            set_day(pg, "uplEnd", today - DAY)
            seen = pg.evaluate(SEEN)
            check(seen["open"] and seen["err"] == db.END_PAST and seen["go"], f"{where} a Kraj before today: {seen}")
            set_day(pg, "uplEnd", add_month(start) + 3 * DAY)                            # by hand: it stays
            set_day(pg, "uplStart", start + DAY)
            seen = pg.evaluate(SEEN)
            check(seen["values"][1:] == [(start + DAY).isoformat(), (add_month(start) + 3 * DAY).isoformat()]
                  and not seen["err"] and not seen["go"], f"{where} Kraj by hand: {seen}")
            if phone:
                pg.keyboard.press("Escape")
                check(not pg.evaluate(SEEN)["open"] and not sent and len(ledger(ivan)) == 1, f"{where} Escape: {sent}")
            else:
                set_day(pg, "uplStart", start); set_day(pg, "uplPaid", start); set_day(pg, "uplEnd", add_month(start))
                with pg.expect_navigation():
                    press(pg.locator("#uplGo"))
                pg.wait_for_load_state("networkidle")
                flash = pg.locator(".alert.ok").inner_text()
                m, row = plan_of(ivan), ledger(ivan)[-1]
                check(flash.startswith(f"Grupni trening (8 treninga/mj): uplata evidentirana — vrijedi do {add_month(start):{D}}")
                      and (m.paid_on, m.next_payment, m.cycle_bounds(today)) == (start, add_month(start), (start, add_month(start)))
                      and (row.paid_on, row.period_start, row.period_end) == (start, start, add_month(start)) and len(sent) == 1,
                      f"{where} sent: {flash!r} {m.next_payment} {sent}")
            ctx.close()
        browser.close()
    print("\n".join(problems + errors))
    assert not problems and not errors, f"{len(problems + errors)} problems, listed above"


# ---------- "Sljedeća uplata": a payment day after Kraj (9.12.2026) ----------
#
# The owner: "I would have four dates tied to each user. We have 'datum
# uplate' when the user paid, 'početak' and 'kraj' which denote the period
# of the subscription and a new date called 'datum iduceg placanja' when the
# dospijece period of 7 days starts ticking for that particular user. The
# default for 'datum iduceg placanja' for each user is the same as 'kraj',
# but he can change it for some users like the ones paying on the 15. of the
# month." Membership.pay_day: Kraj (next_payment) and the days after it staff
# set (pay_shift_days), with "Odgodi uplatu" (db.set_pay_day) or as an
# uplata's fourth date (record_payment's pay_day).

def test_the_payment_day_migration_adds_its_column_and_takes_it_away():
    """a0e23ad136d0 after e63a9f2cb4d5, run on qmt_test as before it: the
    column as the model has it, a small integer, NULL on every row there
    (every date as it was), and its CHECK (1 to 20 or NULL: the same day as
    Kraj is NULL); downgrade drops both, the rows staying; a second upgrade
    makes them again."""
    from alembic.autogenerate import compare_metadata
    from sqlalchemy.exc import IntegrityError

    mig = _migration("a0e23ad136d0_membership_pay_shift_days.py")
    assert (mig.revision, mig.down_revision) == ("a0e23ad136d0", "e63a9f2cb4d5")
    ivan = make_user("ivan@test.local", plans=("grupni", "online"))
    with db.engine.begin() as conn:                                          # the table as before the revision
        conn.execute(sa_text("ALTER TABLE memberships DROP COLUMN pay_shift_days"))
    _run(mig.upgrade)
    with db.engine.connect() as conn:
        diffs = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert [d for d in diffs if "pay_shift_days" in repr(d)] == []
    cols = {c["name"]: c for c in sa_inspect(db.engine).get_columns("memberships")}
    assert cols["pay_shift_days"]["nullable"] and str(cols["pay_shift_days"]["type"]) == "SMALLINT"
    with db.engine.connect() as conn:
        assert conn.execute(sa_text("SELECT pay_shift_days FROM memberships WHERE user_id = :u"),
                            {"u": ivan}).scalars().all() == [None, None]
    for days, takes in ((0, False), (1, True), (20, True), (21, False), (-3, False), (None, True)):
        try:
            with db.engine.begin() as conn:
                conn.execute(sa_text("UPDATE memberships SET pay_shift_days = :d WHERE user_id = :u AND plan = 'grupni'"),
                             {"d": days, "u": ivan})
            took = True
        except IntegrityError:
            took = False
        assert took == takes, days
    _run(mig.downgrade)
    assert "pay_shift_days" not in {c["name"] for c in sa_inspect(db.engine).get_columns("memberships")}
    with db.engine.connect() as conn:
        assert conn.execute(sa_text("SELECT count(*) FROM memberships")).scalar() == 2
    _run(mig.upgrade)
    assert "pay_shift_days" in {c["name"] for c in sa_inspect(db.engine).get_columns("memberships")}


def test_a_payment_day_parts_what_is_due_from_the_period_and_runs_a_lapsed_plan_again():
    """"Odgodi uplatu" without an uplata (db.set_pay_day): Kraj 10 days ago,
    the plan lapsed by its own dates; its payment day set 14 days after
    Kraj, it runs again (the intended use), green and bookable, nothing due
    before that day, dospijeće a week after it. Nothing else moves: Kraj,
    the uplata's dates, the ledger, the cycle and its paket. His page says
    the payment day where it says "Sljedeća uplata" and "Uplata je
    dospjela", and once lapsed again, where a new uplata starts, Kraj. Since
    15.12.2026 in the member's words: "vrijedi do" Kraj ("je vrijedila do",
    Kraj past), "najkasnije do" dospijeće. The online plan's tier
    (db.online_tier, a statement) reads the same dospijeće."""
    uid = make_user("ivan@test.local")
    db.record_payment(uid, "grupni", sessions_per_cycle=8)
    db.record_payment(uid, "online", tier="pro")
    today = config.today()
    kraj = today - 10 * DAY
    for plan in ("grupni", "online"):
        set_membership(uid, plan, next_payment=kraj, paid_on=sub_month(kraj))
    was = (whole(uid, "grupni"), len(ledger(uid)))
    assert member_status_of(uid) == "lapsed" and db.online_tier(uid) is None and db.active_plan_kinds(uid) == set()
    pay = kraj + 14 * DAY                                                   # in 4 days
    m = db.set_pay_day(uid, "grupni", pay)
    assert (m.next_payment, m.pay_shift_days, m.pay_day, m.dospijece) == (kraj, 14, pay, pay + 7 * DAY)
    assert (whole(uid, "grupni"), len(ledger(uid))) == was and extensions(uid) == []
    assert db.active_plan_kinds(uid) == {"grupni"} and not plan_of(uid).is_due(today) and member_status_of(uid) == "active"
    assert m.cycle_bounds(today) == (kraj, add_month(kraj)) and m.cycle_bounds(kraj - DAY) == (sub_month(kraj), kraj)
    assert m.quota_on(today) == 8
    assert db.cycle_usage(uid, "grupni") == {"used": 0, "quota": 8, "start": kraj, "end": add_month(kraj)}
    c = text(card(client_for("ivan@test.local").get("/moja-clanarina").text, "grupni"))
    assert f"Sljedeća uplata {pay:{D}}, najkasnije do {pay + 7 * DAY:{D}}" in c and f"Vrijedi do {kraj:{D}}" in c
    assert (f"Članarina je vrijedila do {kraj:{D}} Sljedeću uplatu obavi najkasnije do {pay + 7 * DAY:{D}} "
            "— na račun.") in c
    m = db.set_pay_day(uid, "grupni", kraj + 8 * DAY)                      # its payment day two days ago: due
    assert plan_of(uid).is_due(today) and member_status_of(uid) == "grace"
    page = client_for("ivan@test.local").get("/moja-clanarina").text
    assert (f"Uplata je dospjela {m.pay_day:{D}} Još možeš rezervirati i trenirati do {m.dospijece:{D}} "
            "Uplati na račun.") in text(card(page, "grupni"))
    assert '<span class="t">dospijeva</span> za 5 dana' in card(page, "grupni")
    db.set_pay_day(uid, "grupni", kraj + 2 * DAY)                          # dospijeće yesterday: lapsed again
    assert member_status_of(uid) == "lapsed"
    c = text(card(client_for("ivan@test.local").get("/moja-clanarina").text, "grupni"))
    assert f"Članarina je vrijedila do {kraj:{D}} Nova uplata počinje od {kraj:{D}}" in c   # the period's Kraj
    db.set_pay_day(uid, "online", kraj + 14 * DAY)
    assert db.online_tier(uid) == "pro"
    db.set_pay_day(uid, "online", kraj)                                     # back on Kraj: NULL, lapsed
    assert db.online_tier(uid) is None and plan_of(uid, "online").pay_shift_days is None


def test_a_members_texts_say_kraj_vrijedi_do_and_dospijece_najkasnije_do():
    """The owner (15.12.2026), of /moja-clanarina's "Vrijedi do 29.12.2026."
    beside "Sljedeća uplata 22.12.2026.": "the clanarina should be until
    22.12. … and 'sljedeca uplata' should say 'najkasnije do 29.12.2026.'
    i.e. the end of grace period"; and of the raspored's "kraj clanarine",
    the day the subscription ends. One vocabulary in every text a member
    reads: "vrijedi do" Kraj ("je vrijedila do" from Kraj's day on: the paid
    period [Početak, Kraj) is over), "najkasnije do" dospijeće, the payment
    day named where staff set it after Kraj; the grace week's sentence from
    the payment day itself, as the chip's "dospijeva". The rules stay: the
    chip, the dates. For a plan that runs, one on its payment day, one
    between it and dospijeće, and a later payment day (Kraj ahead, between
    Kraj and it, on it): /moja-clanarina's facts and sentence, the line
    under the raspored's month; /pretplata's "Vrijedi do" an online plan's
    Kraj."""
    uid = make_user("ivan@test.local", plans=("grupni", "online"))
    today = config.today()
    c = client_for("ivan@test.local")

    def seen(kraj: date, shift: int | None = None) -> tuple:
        set_membership(uid, "grupni", next_payment=kraj, paid_on=sub_month(kraj), pay_shift_days=shift)
        m = plan_of(uid)
        mine = card(c.get("/moja-clanarina").text, "grupni")
        page = c.get("/raspored?view=month").text
        i = page.index('<p class="hint month-note">')
        return m, text(mine), text(page[i:page.index("</p>", i)]), mine

    states = (
        # (Kraj, the days to the payment day, the chip, Kraj said in the past, the grace week's sentence)
        (today + 5 * DAY, None, '<span class="chip ok"><span class="t">aktivna</span></span>', False, False),   # it runs
        (today, None, '<span class="t">dospijeva</span> za 7 dana', True, True),               # its payment day
        (today - 3 * DAY, None, '<span class="t">dospijeva</span> za 4 dana', True, True),     # between it and dospijeće
        (today + 5 * DAY, 10, '<span class="chip ok"><span class="t">aktivna</span></span>', False, False),  # later, Kraj ahead
        (today - 3 * DAY, 10, '<span class="chip ok"><span class="t">aktivna</span></span>', True, False),   # between Kraj and it
        (today - 10 * DAY, 10, '<span class="t">dospijeva</span> za 7 dana', True, True))      # on the later one
    for kraj, shift, chip, past, grace in states:
        m, said, note, html = seen(kraj, shift)
        pay, last = m.pay_day, m.dospijece
        where = (kraj, shift)
        assert pay == kraj + (shift or 0) * DAY and last == pay + 7 * DAY, where
        assert chip in html, where
        named = f"{pay:{D}}, " if shift else ""
        assert f"Sljedeća uplata {named}najkasnije do {last:{D}}" in said and f"Vrijedi do {kraj:{D}}" in said, (where, said)
        if grace:
            assert f"Uplata je dospjela {pay:{D}} Još možeš rezervirati i trenirati do {last:{D}} Uplati na račun." in said, where
        else:
            words = "Članarina je vrijedila do" if past else "Članarina vrijedi do"
            assert f"{words} {kraj:{D}} Sljedeću uplatu obavi najkasnije do {last:{D}} — na račun." in said, (where, said)
        words = "Članarina je vrijedila do" if past else "Članarina vrijedi do"
        assert note == f"{words} {kraj:{D}} Uplata najkasnije do {last:{D}}", (where, note)
        assert f"vrijedi do {last:{D}}" not in (said + " " + note).lower(), where       # never dospijeće
    online = plan_of(uid, "online")
    assert f"Vrijedi do {online.next_payment:{D}}" in text(c.get("/pretplata/start").text)


def test_a_payment_day_out_of_its_bounds_or_of_no_such_plan_is_refused():
    """db.set_pay_day refuses, each with its sentence, nothing changed: a
    day before Kraj, one more than 20 days after it (the limits pass), a
    plan he does not hold, one held by termini (no payment day), an account
    gone. The same day as Kraj is stored as NULL."""
    uid = make_user("ivan@test.local", plans=("grupni",))
    db.record_payment(uid, "reformer", slots=3)
    kraj = plan_of(uid).next_payment
    for day, said in ((kraj - DAY, db.PAY_DAY_BEFORE_END), (kraj + 21 * DAY, db.PAY_DAY_TOO_FAR)):
        with pytest.raises(db.BookingError) as e:
            db.set_pay_day(uid, "grupni", day)
        assert str(e.value) == said and plan_of(uid).pay_shift_days is None, day
    assert db.PAY_DAY_BEFORE_END == "Sljedeća uplata ne može biti prije kraja razdoblja."
    assert db.PAY_DAY_TOO_FAR == "Sljedeća uplata može biti najviše 20 dana nakon kraja razdoblja."
    assert db.NO_PAY_DAY_BY_SLOT == "Plan po terminima nema datum sljedeće uplate."
    for plan, said in (("online", db.NO_PLAN_TO_EXTEND), ("reformer", db.NO_PAY_DAY_BY_SLOT)):
        with pytest.raises(db.BookingError) as e:
            db.set_pay_day(uid, plan, kraj + DAY)
        assert str(e.value) == said, plan
    with pytest.raises(db.BookingError) as e:
        db.set_pay_day(uid + 1000, "grupni", kraj + DAY)
    assert str(e.value) == db.ACCOUNT_GONE
    assert db.set_pay_day(uid, "grupni", kraj + 20 * DAY).pay_shift_days == 20      # the limit passes
    assert db.set_pay_day(uid, "grupni", kraj).pay_shift_days is None               # Kraj itself: NULL


def test_every_change_but_the_rows_end_keeps_the_payment_day():
    """The plan's standing arrangement: an uplata recorded between Kraj and
    the payment day, and one in the 7 days after the payment day, both buy
    the month from Kraj (not from today), the next payment day the new Kraj
    and the same days after it; typed Početak and Kraj keep it, so do
    "Produlji", both undos (bringing back no other days) and a card
    payment. "Ukloni" drops it with the row, and so does an undo that
    removes the plan."""
    uid = make_user("ivan@test.local")
    db.record_payment(uid, "grupni", sessions_per_cycle=8)
    today = config.today()
    kraj = today - 5 * DAY                                                  # the payment day in 9 days
    set_membership(uid, "grupni", next_payment=kraj, paid_on=sub_month(kraj))
    db.set_pay_day(uid, "grupni", kraj + 14 * DAY)
    assert plan_of(uid).is_active(today) and not plan_of(uid).is_due(today)
    m = db.record_payment(uid, "grupni", sessions_per_cycle=8)
    assert (m.next_payment, m.pay_shift_days, m.pay_day) == (add_month(kraj), 14, add_month(kraj) + 14 * DAY)
    kraj = today - 17 * DAY                                                 # the payment day 3 days ago
    set_membership(uid, "grupni", next_payment=kraj, paid_on=sub_month(kraj), extended=None)
    assert plan_of(uid).is_due(today)
    m = db.record_payment(uid, "grupni", sessions_per_cycle=8)
    assert (m.next_payment, m.pay_day) == (add_month(kraj), add_month(kraj) + 14 * DAY)
    start = today - 2 * DAY                                                 # typed Početak and Kraj
    m = db.record_payment(uid, "grupni", sessions_per_cycle=8, start=start, end=add_month(start))
    assert (m.next_payment, m.pay_day) == (add_month(start), add_month(start) + 14 * DAY)
    m = db.extend_membership(uid, "grupni", 10)
    assert (m.pay_shift_days, m.pay_day) == (14, add_month(start) + 24 * DAY)
    _, m = db.void_last_extension(uid, "grupni", None)
    assert (m.pay_shift_days, m.pay_day) == (14, add_month(start) + 14 * DAY)
    db.set_pay_day(uid, "grupni", m.next_payment + 3 * DAY)               # changed after that uplata
    _, m = db.void_last_payment(uid, "grupni", None)
    assert m.pay_shift_days == 3 and m.next_payment == add_month(kraj)      # its dates back, the days as they are
    m = db.record_payment(uid, "grupni", "stripe", stripe_invoice_id="in_1", stripe_subscription_id="sub_1")
    assert m.pay_shift_days == 3
    db.clear_subscription("sub_1")
    assert plan_of(uid).pay_shift_days == 3
    assert db.remove_membership(uid, "grupni")                              # "Ukloni": the row and its days go
    m = db.record_payment(uid, "grupni")
    assert (m.pay_shift_days, m.pay_day) == (None, m.next_payment)
    ana = make_user("ana@test.local")
    db.record_payment(ana, "online")
    db.set_pay_day(ana, "online", plan_of(ana, "online").next_payment + 5 * DAY)
    _, kept = db.void_last_payment(ana, "online", None)                     # the uplata that made the plan
    assert kept is None and db.record_payment(ana, "online").pay_shift_days is None


def test_the_fourth_date_of_an_uplata_sets_the_payment_day():
    """record_payment's `pay_day` ("Sljedeća uplata"): left as the dialog
    offers it (the uplata's Kraj and the plan's days), the uplata is the
    rule's, the same rows and the same `before`; typed, alone or with
    Početak and Kraj, the plan's days become it minus the uplata's Kraj (0
    is NULL), and it types no period. Refused after the three dates' own
    rules, each with its sentence, nothing written; an undo keeps the days
    it set (no other ones come back). Termini and a card payment carry
    none (a ValueError). Where the plan's payment day is after Kraj, the
    later Početak an early renewal may have is named "kraj razdoblja"."""
    uid, twin = make_user("ivan@test.local"), make_user("ana@test.local")
    today = config.today()
    for u in (uid, twin):
        db.record_payment(u, "grupni", sessions_per_cycle=8)
        db.set_pay_day(u, "grupni", plan_of(u).next_payment + 6 * DAY)
    held = plan_of(uid)
    paid, start, end = db.uplata_dates(held, "grupni", today)
    db.record_payment(twin, "grupni", sessions_per_cycle=8)
    db.record_payment(uid, "grupni", sessions_per_cycle=8, paid_on=paid, start=start, end=end,
                      pay_day=held.pay_day_for(end))
    assert whole(uid, "grupni") == whole(twin, "grupni") and plan_of(uid).pay_shift_days == plan_of(twin).pay_shift_days == 6
    a, b = ledger(twin)[-1], ledger(uid)[-1]
    assert (b.paid_on, b.period_start, b.period_end) == (a.paid_on, None, None) and before_of(b) == before_of(a)
    nxt = add_month(plan_of(uid).next_payment)                              # the next uplata's Kraj, by the rule
    m = db.record_payment(uid, "grupni", sessions_per_cycle=8, pay_day=nxt + 15 * DAY)
    assert (m.next_payment, m.pay_shift_days, m.pay_day) == (nxt, 15, nxt + 15 * DAY)
    assert (ledger(uid)[-1].period_start, ledger(uid)[-1].period_end) == (None, None)
    start = today - 3 * DAY
    m = db.record_payment(uid, "grupni", sessions_per_cycle=8, start=start, end=add_month(start),
                          pay_day=add_month(start) + 9 * DAY)
    assert (m.next_payment, m.pay_shift_days) == (add_month(start), 9)
    assert (ledger(uid)[-1].period_start, ledger(uid)[-1].period_end) == (start, add_month(start))
    db.void_last_payment(uid, "grupni", None)
    assert plan_of(uid).pay_shift_days == 9                                 # not the 15 of before it
    nxt = add_month(plan_of(uid).next_payment)
    assert db.record_payment(uid, "grupni", pay_day=nxt).pay_shift_days is None      # on Kraj: NULL
    was = (whole(uid, "grupni"), plan_of(uid).pay_shift_days, len(ledger(uid)))
    nxt = add_month(plan_of(uid).next_payment)
    for kw, said in ((dict(pay_day=nxt - DAY), db.PAY_DAY_BEFORE_END), (dict(pay_day=nxt + 21 * DAY), db.PAY_DAY_TOO_FAR),
                     (dict(start=today - 40 * DAY, end=today - DAY, pay_day=today - 2 * DAY), db.END_PAST)):
        with pytest.raises(db.BookingError) as e:
            db.record_payment(uid, "grupni", **kw)
        assert str(e.value) == said, kw
        assert (whole(uid, "grupni"), plan_of(uid).pay_shift_days, len(ledger(uid))) == was, kw
    assert db.record_payment(uid, "grupni", pay_day=nxt + 20 * DAY).pay_shift_days == 20     # the limit passes
    with pytest.raises(ValueError):
        db.record_payment(uid, "individualni", slots=2, pay_day=today)
    with pytest.raises(ValueError):
        db.record_payment(uid, "grupni", "stripe", stripe_invoice_id="in_9", stripe_subscription_id="sub_9",
                          pay_day=add_month(nxt))
    assert len(ledger(uid)) == was[2] + 1 and "individualni" not in {m.plan for m in db.memberships_for(uid)}
    due = plan_of(uid).next_payment                                         # a renewal paid early: Početak may be Kraj
    with pytest.raises(db.BookingError) as e:
        db.record_payment(uid, "grupni", start=today + DAY, end=today + 40 * DAY)
    assert str(e.value) == db.START_AHEAD_END.format(f"{due:{D}}") == \
        f"Početak ne može biti nakon današnjeg dana, osim {due:{D}} (kraj razdoblja)."


def test_the_termini_on_trust_run_from_kraj_through_the_later_dospijece():
    """db.trust_counts' window (9.12.2026): from Kraj, where the paid period
    ends, through dospijeće a week after the payment day; a lapsed plan's
    termini in it are unpaid, the days before a later payment day too."""
    uid = make_user("ivan@test.local", plans=("grupni",))
    today = config.today()
    kraj = today - 20 * DAY
    set_membership(uid, "grupni", next_payment=kraj, paid_on=sub_month(kraj))
    trained(uid, kraj + 2 * DAY, kraj + 12 * DAY, kraj + 18 * DAY)
    assert trust(uid, "grupni") == 1                                        # Kraj through its 7th day
    db.set_pay_day(uid, "grupni", kraj + 10 * DAY)                         # dospijeće 3 days ago: still lapsed
    assert not plan_of(uid).is_active(today) and trust(uid, "grupni") == 2


def plan_held_while(uid: int, plan: str, *calls) -> list:
    """Each call in a thread of its own, in turn, while a third connection
    holds the member's membership row of `plan` FOR UPDATE: the first starts
    and waits on it, then the next (each once the one before waits); then
    the row goes, and they meet in that order (tests/test_korisnici.py's
    race). Each call's result or exception."""
    out: list = [None] * len(calls)
    waiting = ("SELECT count(DISTINCT l.pid) FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid "
               "WHERE NOT l.granted AND a.datname = current_database()")

    def run(i, fn):
        try:
            out[i] = fn()
        except Exception as e:                                               # noqa: BLE001 — the result to assert on
            out[i] = e

    def until_waiting(n: int) -> None:
        with db.engine.connect() as probe:
            for _ in range(100):                                             # 5 s at most
                if probe.execute(sa_text(waiting)).scalar() >= n:
                    return
                time.sleep(0.05)
        raise AssertionError(f"{n} not waiting")

    holder = db.engine.connect()
    tx = holder.begin()
    holder.execute(sa_text("SELECT id FROM memberships WHERE user_id = :u AND plan = :p FOR UPDATE"),
                   {"u": uid, "p": plan})
    threads = []
    for i, fn in enumerate(calls):
        threads.append(threading.Thread(target=run, args=(i, fn)))
        threads[-1].start()
        until_waiting(i + 1)
    out.append(plan_of(uid, plan).pay_shift_days)                           # what a reader sees while they wait
    tx.commit()
    holder.close()
    for th in threads:
        th.join(15)
        assert not th.is_alive()
    return out


def test_a_payment_day_waits_for_a_held_plan_and_takes_turns_with_a_booking():
    """db.set_pay_day under the member's row, then his membership's (the
    house order): with a third connection holding the membership row, it
    waits, nothing changed meanwhile, then applies. With a booking of a
    termin after the plan's dospijeće by Kraj and inside the one a payment
    day 10 days after Kraj gives, in both orders: the day set first, the
    booking goes in after it (it reads the new day under the lock); booked
    first, it is refused with its sentence and the day is set after it. No
    deadlock, no other error."""
    uid = make_user("ivan@test.local", plans=("grupni",))
    today = config.today()
    kraj = today - 5 * DAY                                                  # dospijeće in 2 days
    set_membership(uid, "grupni", next_payment=kraj, paid_on=sub_month(kraj))
    pay = kraj + 10 * DAY                                                   # dospijeće in 12 days
    out = plan_held_while(uid, "grupni", lambda: db.set_pay_day(uid, "grupni", pay))
    assert out[1] is None and isinstance(out[0], Membership) and plan_of(uid).pay_shift_days == 10
    db.set_pay_day(uid, "grupni", kraj)
    day = today + 5 * DAY
    sid = db.add_oneoff_session("Grupni trening", datetime(day.year, day.month, day.day, 18, tzinfo=config.TZ), 60, 8, None)
    book, move = (lambda: db.book(uid, sid)), (lambda: db.set_pay_day(uid, "grupni", pay))
    out = plan_held_while(uid, "grupni", move, book)                        # the day first: booked
    assert isinstance(out[0], Membership) and out[1] is None, out
    assert db.user_booking_ids(uid, [sid]) == {sid} and plan_of(uid).pay_shift_days == 10
    with db.session_scope() as s:
        s.execute(sa_text("DELETE FROM bookings WHERE session_id = :s"), {"s": sid})
    db.set_pay_day(uid, "grupni", kraj)
    out = plan_held_while(uid, "grupni", book, move)                        # booked first: refused, then the day
    assert isinstance(out[0], db.BookingError) and str(out[0]) == (
        f"Uplata najkasnije do {kraj + 7 * DAY:%-d.%-m.} — za kasnije termine treba nova uplata."), out
    assert isinstance(out[1], Membership) and plan_of(uid).pay_shift_days == 10 and db.user_booking_ids(uid, [sid]) == set()


def test_odgodi_uplatu_on_the_page_sets_the_payment_day_and_says_it():
    """/clanarine: a plan held by the month has "Odgodi uplatu", a pill that
    opens the page's one dialog (#odgDlg, shown by its script alone) with
    its Kraj and its payment day in force; a plan held by termini has none.
    POST …/odgodi (staff alone) sets it and says the payment day, dospijeće
    and the period's end, the search kept; the row's "Sljedeća uplata" is
    then that day, "Dospijeće" its 7th after, a line under the plan says
    "Razdoblje do …", what an uplata buys keeps the days ("…, sljedeća
    uplata …, najkasnije do …": since 15.12.2026 in the member's words, the
    flash's Kraj "vrijedi do"), and its forms carry them. Set back to Kraj,
    the sentence says so and the line goes. Each refusal shows on the page."""
    make_user("trener@test.local", is_trainer=True)
    ivan = make_user("ivan@test.local")
    db.record_payment(ivan, "grupni", sessions_per_cycle=8)
    db.record_payment(ivan, "reformer", slots=3)
    kraj = plan_of(ivan).next_payment
    t, member = client_for("trener@test.local"), client_for("ivan@test.local")
    here = {"referer": "http://testserver/clanarine?q=ivan"}

    def odgodi(client=t, **data):
        return client.post(f"/clanarine/{ivan}/odgodi", data=data, headers=here, follow_redirects=False)

    def pills(html: str, mark: str) -> list[dict]:
        return [{k: unescape(v) for k, v in re.findall(r'([\w-]+)="([^"]*)"', tag)}
                for tag in re.findall(r"<button[^>]*" + mark + r"[^>]*>", html)]

    page = t.get("/clanarine").text
    mine = member_card(page, "ivan@test.local")
    assert page.count('<dialog id="odgDlg"') == 1 and all("data-odgodi hidden" in tag for tag in
                                                          re.findall(r"<button[^>]*data-odgodi[^>]*>", page))
    assert [(b["data-action"], b["data-plan"], b["data-label"], b["data-who"], b["data-end"], b["data-day"], b["aria-label"])
            for b in pills(mine, "data-odgodi")] == [
        (f"/clanarine/{ivan}/odgodi", "grupni", "Grupni trening", "ivan Test", kraj.isoformat(), kraj.isoformat(),
         "Odgodi uplatu: Grupni trening, ivan Test")]
    assert '<div class="hint next-cycle">Razdoblje do' not in mine
    pay = kraj + 14 * DAY
    r = odgodi(plan="grupni", date=pay.isoformat())
    assert r.status_code == 303 and unquote(r.headers["location"]) == (
        f"/clanarine?q=ivan&ok=Grupni trening: vrijedi do {kraj:{D}}, sljedeća uplata {pay:{D}}, "
        f"najkasnije do {pay + 7 * DAY:{D}}")
    assert plan_of(ivan).pay_shift_days == 14
    mine = member_card(t.get("/clanarine").text, "ivan@test.local")
    cells = [text(td) for td in re.findall(r'<td class="cl-d">(.*?)</td>', mine, re.S)]
    assert cells[1:3] == [f"Sljedeća {pay:{D}} ·", f"Dospijeće {pay + 7 * DAY:{D}}"]
    assert f'<div class="hint next-cycle">Razdoblje do {kraj:{D}}</div>' in mine
    nxt = add_month(kraj)                                                   # what an uplata buys now
    assert (f'<div class="hint next-cycle">Uplata produljuje do {nxt:%-d.%-m.}, sljedeća uplata '
            f'{nxt + 14 * DAY:%-d.%-m.}, najkasnije do {nxt + 21 * DAY:%-d.%-m.}</div>') in mine
    (row,) = [f for f in forms_of(mine) if f["action"].endswith("/uplata") and f.get("data-by") == "month"]
    assert row["data-shift"] == "14"
    assert [b.get("data-shift") for b in pills(mine, "data-extend")] == ["14", None]
    assert [b["data-day"] for b in pills(mine, "data-odgodi")] == [pay.isoformat()]
    r = odgodi(plan="grupni", date=kraj.isoformat())
    assert unquote(r.headers["location"]) == (
        f"/clanarine?q=ivan&ok=Grupni trening: sljedeća uplata opet na kraju razdoblja, {kraj:{D}}, "
        f"najkasnije do {kraj + 7 * DAY:{D}}")
    assert plan_of(ivan).pay_shift_days is None
    assert '<div class="hint next-cycle">Razdoblje do' not in member_card(t.get("/clanarine").text, "ivan@test.local")
    bad = "Datum nije ispravan — odaberi ga u kalendaru."
    for data, said in (({"plan": "grupni", "date": (kraj - DAY).isoformat()}, db.PAY_DAY_BEFORE_END),
                       ({"plan": "grupni", "date": (kraj + 21 * DAY).isoformat()}, db.PAY_DAY_TOO_FAR),
                       ({"plan": "grupni", "date": "x"}, bad), ({"plan": "grupni", "date": "2026-02-30"}, bad),
                       ({"plan": "grupni"}, bad),
                       ({"plan": "reformer", "date": kraj.isoformat()}, db.NO_PAY_DAY_BY_SLOT),
                       ({"plan": "online", "date": kraj.isoformat()}, db.NO_PLAN_TO_EXTEND)):
        r = odgodi(**data)
        assert unquote(r.headers["location"]) == f"/clanarine?q=ivan&error={said}", data
        assert f'<div class="alert" role="alert">\n      <span>{said}</span>' in t.get(r.headers["location"]).text, data
    assert odgodi(member, plan="grupni", date=pay.isoformat()).status_code == 403
    assert odgodi(plan="bogus", date=pay.isoformat()).status_code == 400
    assert plan_of(ivan).pay_shift_days is None


def test_staffs_sentences_name_the_payment_day_and_where_the_period_ends():
    """Where the payment day is after Kraj, every staff sentence that says
    "sljedeća uplata" says that day, dospijeće a week after it and Kraj:
    an uplata's flash, "Produlji"'s, both undos' flashes and both undos'
    questions (the days kept: the payment day the Kraj they restore gives).
    Since 15.12.2026 in the member's words (the owner: staff's pages
    "should switch to the same wording"): "vrijedi do" Kraj, "sljedeća
    uplata" the payment day, "najkasnije do" dospijeće (until then the
    payment day, "(vrijedi do" dospijeće")" and ", razdoblje do" Kraj).
    Through the route an uplata's fourth date sets the days; one that is no
    date, or before Kraj, is refused with its sentence and nothing
    recorded; one sent for a plan held by termini is not read."""
    make_user("trener@test.local", is_trainer=True)
    ivan = make_user("ivan@test.local")
    db.record_payment(ivan, "grupni", sessions_per_cycle=8)
    today = config.today()
    kraj = plan_of(ivan).next_payment
    db.set_pay_day(ivan, "grupni", kraj + 14 * DAY)
    t = client_for("trener@test.local")
    new = add_month(kraj)                                                   # what the next uplata buys
    r = t.post(f"/clanarine/{ivan}/uplata", data={"plan": "grupni", "sessions": "8"}, follow_redirects=False)
    assert unquote(r.headers["location"]) == (
        f"/clanarine?ok=Grupni trening (8 treninga/mj): uplata evidentirana — vrijedi do {new:{D}}, "
        f"sljedeća uplata {new + 14 * DAY:{D}}, najkasnije do {new + 21 * DAY:{D}}")

    def undo() -> dict:
        (form,) = [f for f in forms_of(member_card(t.get("/clanarine").text, "ivan@test.local")) if "/ponisti" in f["action"]]
        return form

    assert undo()["data-confirm"] == (
        f"Grupni trening za ivan Test — uplata od {today:{D}} Članarina se vraća na: vrijedi do {kraj:{D}}, "
        f"sljedeća uplata {kraj + 14 * DAY:{D}}, najkasnije do {kraj + 21 * DAY:{D}}")
    r = t.post(f"/clanarine/{ivan}/produlji", data={"plan": "grupni", "days": "10", "extra": "0"}, follow_redirects=False)
    longer = new + 10 * DAY
    assert unquote(r.headers["location"]) == (
        f"/clanarine?ok=Grupni trening: produljeno za 10 dana — vrijedi do {longer:{D}}, "
        f"sljedeća uplata {longer + 14 * DAY:{D}}, najkasnije do {longer + 21 * DAY:{D}}")
    assert undo()["data-confirm"].endswith(
        f"Članarina se vraća na: vrijedi do {new:{D}}, sljedeća uplata {new + 14 * DAY:{D}}, "
        f"najkasnije do {new + 21 * DAY:{D}}")
    r = t.post(f"/clanarine/{ivan}/ponisti-produljenje", data=undo()["hidden"], follow_redirects=False)
    assert unquote(r.headers["location"]) == (
        f"/clanarine?ok=Grupni trening: produljenje za 10 dana je poništeno — vrijedi do {new:{D}}, "
        f"sljedeća uplata {new + 14 * DAY:{D}}, najkasnije do {new + 21 * DAY:{D}}")
    r = t.post(f"/clanarine/{ivan}/ponisti", data=undo()["hidden"], follow_redirects=False)
    assert unquote(r.headers["location"]) == (
        f"/clanarine?ok=Grupni trening: uplata od {today:{D}} je poništena — vrijedi do {kraj:{D}}, "
        f"sljedeća uplata {kraj + 14 * DAY:{D}}, najkasnije do {kraj + 21 * DAY:{D}}")
    assert plan_of(ivan).pay_shift_days == 14                               # every change kept it
    r = t.post(f"/clanarine/{ivan}/uplata", data={"plan": "grupni", "sessions": "8", "pay_day": (new + 5 * DAY).isoformat()},
               follow_redirects=False)
    assert "ok=" in r.headers["location"] and plan_of(ivan).pay_shift_days == 5
    n = len(ledger(ivan))
    after = add_month(plan_of(ivan).next_payment)                           # the next uplata's Kraj
    for value, said in (("x", "Datum nije ispravan — odaberi ga u kalendaru."),
                        ((after - DAY).isoformat(), db.PAY_DAY_BEFORE_END)):
        r = t.post(f"/clanarine/{ivan}/uplata", data={"plan": "grupni", "pay_day": value}, follow_redirects=False)
        assert unquote(r.headers["location"]) == f"/clanarine?error={said}" and len(ledger(ivan)) == n, value
    r = t.post(f"/clanarine/{ivan}/uplata", data={"plan": "reformer", "slots": "2", "pay_day": "x"}, follow_redirects=False)
    assert unquote(r.headers["location"]).startswith("/clanarine?ok=Reformer: uplata evidentirana — 2 termina")


def test_the_uplata_dialogs_fourth_date_in_a_browser(server):
    """"Sljedeća uplata" in "Evidentiraj uplatu"'s dialog (9.12.2026), on a
    phone (390 dark, 360 light, touch) and a desktop (1280 light): a member
    whose payment day is 14 days after Kraj; his row's dialog offers four
    dates, the fourth the uplata's Kraj and those days, its line naming it
    ("…, sljedeća uplata …, najkasnije do …" since 15.12.2026, the member's
    words; "(vrijedi do …)" until then); a new Kraj moves it, the days
    kept, until it is picked by hand; one before Kraj or more than 20 days
    after it says its rule's sentence and "Evidentiraj" waits; one on Kraj
    leaves the line as before. A plan held by termini shows none and sends
    none. The four fit the dialog, the dialog the window, every target 32px
    at least on a phone. Sent (1280px), the days are the plan's."""
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright

    make_user("trener@test.local", is_trainer=True)
    ivan = make_user("ivan@test.local")
    db.update_profile(ivan, "Aleksandra Magdalena", "Vukovićević Horvatović", date(1990, 1, 1), "")
    db.record_payment(ivan, "grupni", sessions_per_cycle=8)
    db.record_payment(ivan, "reformer", slots=2)
    today = config.today()
    kraj = today - 2 * DAY                                                  # the payment day in 12 days
    set_membership(ivan, "grupni", next_payment=kraj, paid_on=sub_month(kraj))
    problems, errors = [], []

    def check(ok: bool, what: str) -> None:
        if not ok:
            problems.append(what)

    SEEN = r"""() => { const d = document.getElementById('uplDlg'), r = d.getBoundingClientRect();
      const shown = e => e.getBoundingClientRect().height > 0, text = id => document.getElementById(id).textContent;
      const els = [...d.querySelectorAll('button')].filter(shown), pay = document.getElementById('uplPay');
      return {open: d.open, says: text('uplSays'), err: text('uplErr'), go: document.getElementById('uplGo').disabled,
        values: ['uplPaid', 'uplStart', 'uplEnd', 'uplPay'].map(id => document.getElementById(id).value),
        payShown: shown(document.getElementById('uplPayField')), payOff: pay.disabled, min: pay.min, max: pay.max,
        fields: [...d.querySelectorAll('.dp-text')].filter(shown).map(e => e.textContent),
        small: innerWidth < 600 ? els.filter(e => e.getBoundingClientRect().height < 32).map(e => e.outerHTML.slice(0, 80)) : [],
        out: [...d.querySelectorAll('*')].filter(e => shown(e) && (e.getBoundingClientRect().right > r.right + 1
                  || e.getBoundingClientRect().left < r.left - 1)).map(e => e.outerHTML.slice(0, 90)),
        fits: r.left >= 0 && r.right <= innerWidth && r.top >= 0 && r.bottom <= innerHeight,
        scroll: d.scrollHeight - d.clientHeight, height: Math.round(r.height),
        overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth}; }"""

    def set_day(pg, field: str, day: date) -> None:
        """A day set as the calendar's pick sets it (its value, then input and change)."""
        pg.evaluate("([id, v]) => { const el = document.getElementById(id); el.value = v;"
                    " el.dispatchEvent(new Event('input', {bubbles: true})); el.dispatchEvent(new Event('change', {bubbles: true})); }",
                    [field, day.isoformat()])

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for w, h, theme in ((390, 844, "dark"), (360, 740, "light"), (1280, 900, "light")):
            where, phone = f"[{w}px {theme}]", w < 600
            set_membership(ivan, "grupni", pay_shift_days=14)
            ctx = browser.new_context(viewport={"width": w, "height": h}, has_touch=phone, is_mobile=phone)
            pg = ctx.new_page()
            pg.on("pageerror", lambda e, where=where: errors.append(f"{where}: {e}"))
            sent = []
            pg.on("request", lambda r: sent.append(r.post_data or "") if r.method == "POST" and "/uplata" in r.url else None)
            pg.goto(server + "/login")
            pg.evaluate(f"() => {{ localStorage.setItem('qmt-theme', '{theme}'); localStorage.setItem('qmt-a2hs', 'installed'); }}")
            pg.fill("main input[name=email]", "trener@test.local"); pg.fill("main input[name=password]", "lozinka123")
            pg.click("main button[type=submit]"); pg.wait_for_load_state("networkidle")
            pg.goto(server + "/clanarine"); pg.wait_for_load_state("networkidle"); pg.evaluate("document.fonts.ready")
            press = (lambda loc: loc.tap()) if phone else (lambda loc: loc.click())
            row = f'form.cl-pay[action="/clanarine/{ivan}/uplata"]'
            press(pg.locator(f"{row}[data-by=month] button[type=submit]"))
            seen = pg.evaluate(SEEN)
            rule = db.uplata_dates(plan_of(ivan), "grupni", today)
            end, offered = rule[2], rule[2] + 14 * DAY
            check(seen["open"] and seen["values"] == [d.isoformat() for d in (*rule, offered)]
                  and seen["fields"] == [f"{d:{D}}" for d in (*rule, offered)] and seen["payShown"] and not seen["payOff"]
                  and (seen["min"], seen["max"]) == (end.isoformat(), (end + 20 * DAY).isoformat())
                  and seen["says"] == f"Uplata produljuje do {end:{D}}, sljedeća uplata {offered:{D}}, najkasnije do {offered + 7 * DAY:{D}}"
                  and not seen["err"] and not seen["go"], f"{where} opened: {seen}")
            check(seen["fits"] and not seen["small"] and not seen["out"] and seen["scroll"] <= 0 and not seen["overflow"],
                  f"{where} the dialog: {seen}")
            set_day(pg, "uplEnd", end + 3 * DAY)                                          # a new Kraj: the day follows
            seen = pg.evaluate(SEEN)
            check(seen["values"][3] == (end + 17 * DAY).isoformat()
                  and seen["says"].startswith(f"Uplata produljuje do {end + 3 * DAY:{D}}, sljedeća uplata {end + 17 * DAY:{D}}"),
                  f"{where} it follows Kraj: {seen}")
            set_day(pg, "uplPay", end + 3 * DAY)                                          # on Kraj: the line as before
            seen = pg.evaluate(SEEN)
            # (since 10.12.2026 a period three days past a month has a number of
            # its own, which the line says after it: "Treninga u razdoblju")
            own = db.sessions_for_period(8, rule[1], end + 3 * DAY)
            check(seen["says"] == f"Uplata produljuje do {end + 3 * DAY:{D}} (sljedeća uplata najkasnije do {end + 10 * DAY:{D}}), {own} treninga u razdoblju"
                  and not seen["err"] and not seen["go"], f"{where} on Kraj: {seen}")
            set_day(pg, "uplEnd", end)                                                    # picked by hand: it stays
            seen = pg.evaluate(SEEN)
            check(seen["values"][3] == (end + 3 * DAY).isoformat() and seen["err"] == "" and not seen["go"],
                  f"{where} by hand: {seen}")
            for day, said in ((end - DAY, db.PAY_DAY_BEFORE_END), (end + 21 * DAY, db.PAY_DAY_TOO_FAR)):
                set_day(pg, "uplPay", day)
                seen = pg.evaluate(SEEN)
                check(seen["err"] == said and seen["go"], f"{where} {day}: {seen}")
            if phone:
                pg.keyboard.press("Escape")
                check(not pg.evaluate(SEEN)["open"] and not sent, f"{where} Escape: {sent}")
                slot_form = pg.locator(f"{row}[data-by=slots]")
                slot_form.locator("input[name=slots]").fill("2")
                press(slot_form.locator("button[type=submit]"))
                seen = pg.evaluate(SEEN)
                check(seen["open"] and not seen["payShown"] and seen["payOff"] and len(seen["fields"]) == 3,
                      f"{where} termini: {seen}")
                pg.keyboard.press("Escape")
            else:
                set_day(pg, "uplPay", end + 9 * DAY)
                with pg.expect_navigation():
                    press(pg.locator("#uplGo"))
                pg.wait_for_load_state("networkidle")
                flash = pg.locator(".alert.ok").inner_text()
                m = plan_of(ivan)
                check(flash.startswith(f"Grupni trening (8 treninga/mj): uplata evidentirana — vrijedi do {end:{D}}, "
                                       f"sljedeća uplata {end + 9 * DAY:{D}}, najkasnije do {end + 16 * DAY:{D}}")
                      and (m.next_payment, m.pay_shift_days) == (end, 9) and len(sent) == 1
                      and f"pay_day={(end + 9 * DAY).isoformat()}" in sent[0], f"{where} sent: {flash!r} {sent}")
            ctx.close()
        browser.close()
    print("\n".join(problems + errors))
    assert not problems and not errors, f"{len(problems + errors)} problems, listed above"


def test_odgodi_uplatu_in_a_browser(server):
    """"Odgodi uplatu" on a phone (390 dark, 360 light, touch) and a desktop
    (1280 dark): the pill opens the dialog for its own plan, its one date
    the payment day in force (Kraj for a plan without days after it), its
    calendar from Kraj to 20 days on, its line saying so ("Sljedeća uplata
    na kraju razdoblja, …"); a later day picked, the line says the period,
    the day and dospijeće ("najkasnije do" since 15.12.2026, the member's
    words), "Tako svaki mjesec dok ne promijeniš."; one
    outside the bounds keeps the line. "Odustani", Escape and the backdrop
    close it with nothing sent. Its calendar opens inside the dialog. Sent,
    the page says so and the row says "Razdoblje do …". Nothing past the
    dialog or the window, every target 32px at least on a phone."""
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright

    make_user("trener@test.local", is_trainer=True)
    ivan = make_user("ivan@test.local")
    db.update_profile(ivan, "Aleksandra Magdalena", "Vukovićević Horvatović", date(1990, 1, 1), "")
    db.record_payment(ivan, "grupni", sessions_per_cycle=8)
    kraj = plan_of(ivan).next_payment
    problems, errors = [], []

    def check(ok: bool, what: str) -> None:
        if not ok:
            problems.append(what)

    SEEN = r"""() => { const d = document.getElementById('odgDlg'), r = d.getBoundingClientRect();
      const shown = e => e.getBoundingClientRect().height > 0, text = id => document.getElementById(id).textContent;
      const els = [...d.querySelectorAll('button')].filter(shown), day = document.getElementById('odgDay');
      const pop = [...d.querySelectorAll('.dp-pop')].find(p => !p.hidden);
      return {open: d.open, what: text('odgWhat'), who: text('odgWho'), says: text('odgSays'), plan: odgPlan.value,
        value: day.value, field: d.querySelector('.dp-text').textContent, min: day.min, max: day.max,
        small: innerWidth < 600 ? els.filter(e => { const b = e.getBoundingClientRect(); return b.height < 32 || b.width < 32; })
                                         .map(e => e.outerHTML.slice(0, 80)) : [],
        out: [...d.querySelectorAll('*')].filter(e => shown(e) && (e.getBoundingClientRect().right > r.right + 1
                  || e.getBoundingClientRect().left < r.left - 1)).map(e => e.outerHTML.slice(0, 90)),
        pop: pop ? [Math.round(pop.getBoundingClientRect().left - r.left), Math.round(r.right - pop.getBoundingClientRect().right)] : null,
        fits: r.left >= 0 && r.right <= innerWidth && r.top >= 0 && r.bottom <= innerHeight,
        overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth}; }"""

    def set_day(pg, day: date) -> None:
        pg.evaluate("v => { const el = document.getElementById('odgDay'); el.value = v;"
                    " el.dispatchEvent(new Event('input', {bubbles: true})); el.dispatchEvent(new Event('change', {bubbles: true})); }",
                    day.isoformat())

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for w, h, theme in ((390, 844, "dark"), (360, 740, "light"), (1280, 900, "dark")):
            where, phone = f"[{w}px {theme}]", w < 600
            db.set_pay_day(ivan, "grupni", kraj)
            ctx = browser.new_context(viewport={"width": w, "height": h}, has_touch=phone, is_mobile=phone)
            pg = ctx.new_page()
            pg.on("pageerror", lambda e, where=where: errors.append(f"{where}: {e}"))
            sent = []
            pg.on("request", lambda r: sent.append(r.url) if r.method == "POST" and "/odgodi" in r.url else None)
            pg.goto(server + "/login")
            pg.evaluate("t => localStorage.setItem('qmt-theme', t)", theme)
            pg.fill("main input[name=email]", "trener@test.local"); pg.fill("main input[name=password]", "lozinka123")
            pg.click("main button[type=submit]"); pg.wait_for_load_state("networkidle")
            pg.goto(server + "/clanarine"); pg.wait_for_load_state("networkidle"); pg.evaluate("document.fonts.ready")
            pill = pg.locator('button[data-odgodi][data-plan="grupni"]')
            press = (lambda loc: loc.tap()) if phone else (lambda loc: loc.click())
            check(pill.is_visible(), f"{where} the pill")
            press(pill)
            seen = pg.evaluate(SEEN)
            check(seen["open"] and (seen["what"], seen["who"], seen["plan"]) == (
                      "Grupni trening", "Aleksandra Magdalena Vukovićević Horvatović", "grupni")
                  and (seen["value"], seen["field"]) == (kraj.isoformat(), f"{kraj:{D}}")
                  and (seen["min"], seen["max"]) == (kraj.isoformat(), (kraj + 20 * DAY).isoformat())
                  and seen["says"] == f"Sljedeća uplata na kraju razdoblja, {kraj:{D}}, najkasnije do {kraj + 7 * DAY:{D}}",
                  f"{where} opened: {seen}")
            check(seen["fits"] and not seen["small"] and not seen["out"] and not seen["overflow"], f"{where} the dialog: {seen}")
            press(pg.locator("#odgDlg .dp-field"))                                          # its calendar in the dialog
            seen = pg.evaluate(SEEN)
            check(seen["pop"] is not None and min(seen["pop"]) >= 0 and not seen["out"], f"{where} the calendar: {seen['pop']}")
            pg.keyboard.press("Escape")                                                    # the calendar shuts, the dialog stays
            pay = kraj + 14 * DAY
            set_day(pg, pay)
            line = (f"Razdoblje do {kraj:{D}}, sljedeća uplata {pay:{D}}, najkasnije do {pay + 7 * DAY:{D}} "
                    "Tako svaki mjesec dok ne promijeniš.")
            check(pg.evaluate(SEEN)["says"] == line, f"{where} the line: {pg.evaluate(SEEN)['says']!r}")
            set_day(pg, kraj + 25 * DAY)                                                   # out of range: the line stays
            check(pg.evaluate(SEEN)["says"] == line and pg.evaluate(SEEN)["open"], f"{where} out of range")
            press(pg.locator("[data-odg-close]"))
            check(not pg.evaluate(SEEN)["open"] and not sent, f"{where} Odustani: {sent}")
            press(pill)
            pg.keyboard.press("Escape")
            check(not pg.evaluate(SEEN)["open"], f"{where} Escape")
            press(pill)
            set_day(pg, pay)
            with pg.expect_navigation():
                press(pg.locator("#odgForm [type=submit]"))
            pg.wait_for_load_state("networkidle")
            flash = pg.locator(".alert.ok").inner_text()
            check(flash == (f"Grupni trening: vrijedi do {kraj:{D}}, sljedeća uplata {pay:{D}}, "
                            f"najkasnije do {pay + 7 * DAY:{D}}")
                  and plan_of(ivan).pay_shift_days == 14 and len(sent) == 1, f"{where} sent: {flash!r} {sent}")
            check(f"Razdoblje do {kraj:{D}}" in pg.locator(".cl-card").first.inner_text(), f"{where} the row's line")
            ctx.close()
        browser.close()
    print("\n".join(problems + errors))
    assert not problems and not errors, f"{len(problems + errors)} problems, listed above"


# ---------- "Treninga u razdoblju": a period's own number of trainings (10.12.2026) ----------
#
# The owner: "we will need to adjust the 8 and 12 to more trainings i.e.
# scale it somehow or Amir should have a button to choose the number of
# trainings I guess since that is a custom pacekt"; "Yes, proportional
# scaling by days … Then a new box appears where he can enter the number of
# trainings the user paid for. The default in that box is scaled as we
# agreed, but he can change it whenever"; "not the 1. but if its not an exact
# integer number of months. I also wouldnt show the box is its 1.12. - 1.2.
# since its obvious what the number of trainings should be. Can Amir edit
# then number of trainings of each user?"; "Is 24 as one count for two months
# right?": "yes". Membership.period_sessions, by the period's first day;
# Membership.quota_on reads it, and with it every reader of the paket.
# "Napomena" on an uplata is at the end: Payment.note.

def periods(uid: int, plan: str = "grupni") -> dict:
    """A plan's periods' own numbers of trainings, by their first day."""
    return plan_of(uid, plan).period_numbers


def pills_of(html: str, mark: str) -> list[dict]:
    """The buttons of a page or a card that carry `mark`, each its attributes (unescaped)."""
    return [{k: unescape(v) for k, v in re.findall(r'([\w-]+)="([^"]*)"', tag)}
            for tag in re.findall(r"<button[^>]*" + mark + r"[^>]*>", html)]


def test_the_note_and_period_migration_adds_its_two_columns_and_takes_them_away():
    """5b2e8d4c7a19 after a0e23ad136d0, run on qmt_test as before it (payments
    without a note, memberships without their periods' numbers, rows in
    both): the columns as the models have them, a 200-character text and a
    text, nullable, NULL on every row there (nothing is scaled: every period
    recorded before counts its paket, as it did); downgrade drops both, the
    rows staying; a second upgrade makes them again."""
    from alembic.autogenerate import compare_metadata

    mig = _migration("5b2e8d4c7a19_payment_note_period_sessions.py")
    assert (mig.revision, mig.down_revision) == ("5b2e8d4c7a19", "a0e23ad136d0")
    today = config.today()
    ivan = make_user("ivan@test.local")
    db.record_payment(ivan, "grupni", sessions_per_cycle=12, start=today - 10 * DAY, end=today + 40 * DAY)
    db.record_payment(ivan, "online")
    with db.engine.begin() as conn:                                          # the tables as before the revision
        conn.execute(sa_text("ALTER TABLE payments DROP COLUMN note"))
        conn.execute(sa_text("ALTER TABLE memberships DROP COLUMN period_sessions"))
    _run(mig.upgrade)
    with db.engine.connect() as conn:
        diffs = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert [d for d in diffs if "payments" in repr(d) or "period_sessions" in repr(d)] == []
    cols = {c["name"]: c for c in sa_inspect(db.engine).get_columns("payments")}
    assert cols["note"]["nullable"] and str(cols["note"]["type"]) == "VARCHAR(200)"
    cols = {c["name"]: c for c in sa_inspect(db.engine).get_columns("memberships")}
    assert cols["period_sessions"]["nullable"] and str(cols["period_sessions"]["type"]) == "TEXT"
    with db.engine.connect() as conn:
        assert conn.execute(sa_text("SELECT note FROM payments WHERE user_id = :u"), {"u": ivan}).scalars().all() == [None, None]
        assert conn.execute(sa_text("SELECT period_sessions FROM memberships WHERE user_id = :u"),
                            {"u": ivan}).scalars().all() == [None, None]
    assert plan_of(ivan).quota_on(today) == 12                              # a period from before: its paket, once
    db.set_period_sessions(ivan, "grupni", 18)
    db.set_payment_note(ivan, "grupni", ledger(ivan)[0].id, "prije povratka")
    _run(mig.downgrade)
    assert "note" not in {c["name"] for c in sa_inspect(db.engine).get_columns("payments")}
    assert "period_sessions" not in {c["name"] for c in sa_inspect(db.engine).get_columns("memberships")}
    with db.engine.connect() as conn:
        assert conn.execute(sa_text("SELECT count(*) FROM payments")).scalar() == 2
        assert conn.execute(sa_text("SELECT count(*) FROM memberships")).scalar() == 2
    _run(mig.upgrade)
    assert "note" in {c["name"] for c in sa_inspect(db.engine).get_columns("payments")}
    assert "period_sessions" in {c["name"] for c in sa_inspect(db.engine).get_columns("memberships")}


def test_the_rule_counts_whole_months_and_scales_what_is_left_by_days():
    """db.sessions_for_period over db.whole_months: the brief's examples (a
    paket of 12 from 1.12. to 15.1. is 18, to 24.1. 21; 15.12.–1.1. is 7;
    7.12.–15.1. 15; a paket of 8 from 7.12. to 12.1. is 9); a plain month
    from any day of two years (the 29th, 30th, 31st, February, a leap
    year's) is nothing, the paket itself; two or more whole months are the
    paket times them, chained as uplate in a row move Kraj (31.1. → 28.2. →
    28.3.); a period shorter than a month is scaled down, at least one; no
    paket, none."""
    rule, months = db.sessions_for_period, db.whole_months
    for paket, start, end, n in ((12, date(2026, 12, 1), date(2027, 1, 15), 18), (12, date(2026, 12, 1), date(2027, 1, 24), 21),
                                 (12, date(2026, 12, 15), date(2027, 1, 1), 7), (12, date(2026, 12, 7), date(2027, 1, 15), 15),
                                 (8, date(2026, 12, 7), date(2027, 1, 12), 9)):
        assert rule(paket, start, end) == n, (paket, start, end)
    day = date(2027, 1, 1)
    while day < date(2029, 1, 1):
        assert months(day, add_month(day)) == (1, 0) and rule(12, day, add_month(day)) is None, day
        day += DAY
    assert months(date(2026, 12, 1), date(2027, 2, 1)) == (2, 0) and rule(12, date(2026, 12, 1), date(2027, 2, 1)) == 24
    assert rule(16, date(2026, 12, 1), date(2027, 3, 1)) == 48
    assert months(date(2027, 1, 31), date(2027, 3, 28)) == (2, 0) and rule(8, date(2027, 1, 31), date(2027, 3, 28)) == 16
    assert months(date(2027, 1, 30), date(2027, 3, 30)) == (2, 2) and rule(12, date(2027, 1, 30), date(2027, 3, 30)) == 25
    assert months(date(2026, 12, 15), date(2027, 1, 1)) == (0, 17)
    assert rule(12, date(2026, 12, 10), date(2026, 12, 11)) == 1 and rule(8, date(2027, 2, 1), date(2027, 2, 16)) == 4
    assert rule(None, date(2026, 12, 1), date(2027, 1, 15)) is None and rule(0, date(2026, 12, 1), date(2027, 2, 1)) is None


def test_an_uplata_gives_its_period_the_rules_number_or_the_one_typed():
    """record_payment by the month with a paket: a period that is no whole
    number of months keeps the rule's number when none is sent (a form
    without the script, or without the box), the one typed when one is; two
    whole months keep the paket twice, one count, a number sent for them
    not read; the paket itself and a plain month store nothing (the column
    stays NULL). The number is that period's alone: the cycle before it and
    the one after it count the paket. A number out of range is refused with
    its sentence, after the dates' own, nothing written. Termini, a plan
    without a paket and Stripe's path never carry one (a ValueError)."""
    today = config.today()
    start, end = today - 10 * DAY, today + 40 * DAY                        # one month and some days, whatever the month
    a, b, c, d = (make_user(f"{n}@test.local") for n in ("ivan", "ana", "sara", "marko"))
    db.record_payment(a, "grupni", sessions_per_cycle=12, start=start, end=end)
    rule = db.sessions_for_period(12, start, end)
    assert rule not in (None, 12) and periods(a) == {start: rule}
    m = plan_of(a)
    assert m.quota_on(today) == m.quota_on(start) == m.quota_on(end - DAY) == rule and m.period_number(today) == rule
    assert m.quota_on(start - DAY) == m.quota_on(end) == 12 and m.period_number(end) is None
    db.record_payment(b, "grupni", sessions_per_cycle=12, start=start, end=end, period_sessions=20)
    assert periods(b) == {start: 20} and plan_of(b).quota_on(today) == 20
    two = add_month(add_month(start))
    db.record_payment(c, "grupni", sessions_per_cycle=12, start=start, end=two, period_sessions=7)
    assert periods(c) == {start: 24} and plan_of(c).cycle_bounds(today) == (start, two) and plan_of(c).quota_on(two - DAY) == 24
    db.record_payment(d, "grupni", sessions_per_cycle=12, start=start, end=end, period_sessions=12)
    db.record_payment(d, "grupni", sessions_per_cycle=12, start=end, end=add_month(end))     # a renewal, a plain month
    assert plan_of(d).period_sessions is None and plan_of(d).quota_on(today) == plan_of(d).quota_on(end) == 12
    was = (whole(d, "grupni"), plan_of(d).period_sessions, len(ledger(d)))
    for n in (0, 301, -1):
        with pytest.raises(db.BookingError) as e:
            db.record_payment(d, "grupni", sessions_per_cycle=12, start=today, end=today + 40 * DAY, period_sessions=n)
        assert str(e.value) == db.PERIOD_SESSIONS_BAD == "Upiši od 1 do 300 treninga.", n
        assert (whole(d, "grupni"), plan_of(d).period_sessions, len(ledger(d))) == was, n
    with pytest.raises(db.BookingError) as e:                                # the dates' refusal comes first
        db.record_payment(d, "grupni", sessions_per_cycle=12, start=today - 40 * DAY, end=today - DAY, period_sessions=0)
    assert str(e.value) == db.END_PAST
    for plan, kw in (("individualni", dict(slots=2)), ("online", {}), ("grupni", dict(method="stripe", stripe_invoice_id="in_7",
                                                                                      stripe_subscription_id="sub_7",
                                                                                      sessions_per_cycle=12))):
        with pytest.raises(ValueError):
            db.record_payment(d, plan, period_sessions=5, **kw)
    assert (whole(d, "grupni"), len(ledger(d))) == was[::2] and {m.plan for m in db.memberships_for(d)} == {"grupni"}


def test_the_periods_number_is_what_booking_and_every_count_read():
    """quota_on reads the period's number, and every reader with it: a paket
    of 12 in a period typed with 18 books its 13th training and refuses the
    19th with booking's own sentence, naming 18 and the period; cycle_usage
    says 18 (the member's "Iskorišteno … u ovom ciklusu", his paket still
    "12 treninga mjesečno"), and a training staff add is refused at 18 too.
    The period after it counts the paket again: a termin after Kraj is
    booked, one of 12."""
    uid = make_user("ivan@test.local")
    today = config.today()
    start, end = today - 40 * DAY, today + 5 * DAY                         # one month and some days, whatever the month
    db.record_payment(uid, "grupni", sessions_per_cycle=12, start=start, end=end, period_sessions=18)
    trained(uid, *(start + k * DAY for k in range(12)))
    assert db.cycle_usage(uid, "grupni") == {"used": 12, "quota": 18, "start": start, "end": end}
    now, after = datetime.now(config.TZ), today + 6 * DAY
    s13, s19, later = (db.add_oneoff_session("Trening", at, 60, 8, None) for at in (
        now + timedelta(days=1), now + timedelta(days=2), datetime(after.year, after.month, after.day, 18, tzinfo=config.TZ)))
    db.book(uid, s13)                                                        # the 13th
    trained(uid, *(start + k * DAY for k in range(12, 17)))
    assert db.cycle_usage(uid, "grupni")["used"] == 18
    with pytest.raises(db.BookingError) as e:
        db.book(uid, s19)                                                    # the 19th
    assert str(e.value) == (f"Iskoristio/la si svih 18 treninga u ciklusu {start:%-d.%-m.}–{end - DAY:%-d.%-m.} — "
                            "otkaži neki termin ili pričekaj sljedeći ciklus.")
    with pytest.raises(db.BookingError) as e:
        db.add_gym_outside(uid, today, plan="grupni")
    assert str(e.value) == db.gym_paket_full(18, start, end)
    page = text(card(client_for("ivan@test.local").get("/moja-clanarina").text, "grupni"))
    assert "Iskorišteno 18 od 18 u ovom ciklusu" in page and "Paket 12 treninga mjesečno" in page
    db.book(uid, later)                                                      # after Kraj: the paket's period
    assert db.cycle_usage(uid, "grupni", after) == {"used": 1, "quota": 12, "start": end, "end": add_month(end)}
    assert db.user_booking_ids(uid, [s13, s19, later]) == {s13, later}


def test_a_renewal_paid_early_keeps_the_running_periods_number_and_has_its_own():
    """The running period's number stays through a renewal recorded early,
    by the rule (a plain month: none of its own, the paket) or typed (its
    own number, from its first day): each period its own, the one after
    them the paket. The renewal's period is its own cycle, so the count of
    the running one is not mixed with it."""
    today = config.today()
    start, end = today - 10 * DAY, today + 40 * DAY
    ivan, ana = make_user("ivan@test.local"), make_user("ana@test.local")
    for uid in (ivan, ana):
        db.record_payment(uid, "grupni", sessions_per_cycle=12, start=start, end=end, period_sessions=20)
    db.record_payment(ivan, "grupni", sessions_per_cycle=12)                # by the rule: the month from Kraj
    m = plan_of(ivan)
    assert periods(ivan) == {start: 20} and m.next_payment == add_month(end)
    assert (m.quota_on(today), m.quota_on(end), m.cycle_bounds(today)) == (20, 12, (start, end))
    later = end + 45 * DAY                                                  # typed: Početak the plan's next payment
    db.record_payment(ana, "grupni", sessions_per_cycle=12, start=end, end=later, period_sessions=17)
    m = plan_of(ana)
    assert periods(ana) == {start: 20, end: 17} and m.cycle_bounds(today) == (start, end) and m.cycle_bounds(end) == (end, later)
    assert (m.quota_on(today), m.quota_on(end), m.quota_on(later - DAY), m.quota_on(later)) == (20, 17, 17, 12)


def test_an_undone_uplata_takes_its_periods_number_and_leaves_the_earlier_ones():
    """"Poništi zadnju uplatu" takes the number of the period that uplata
    bought away with it and leaves the earlier period's as it is, also one
    staff changed after that uplata ("Treninga"); an uplata typed again over
    a period's own first day, undone, gives that day back the number it had
    before. An undo that removes the plan takes everything with the row."""
    today = config.today()
    start, end = today - 10 * DAY, today + 40 * DAY
    uid = make_user("ivan@test.local")
    db.record_payment(uid, "grupni", sessions_per_cycle=12, start=start, end=end, period_sessions=20)
    db.set_period_sessions(uid, "grupni", 22)
    db.record_payment(uid, "grupni", sessions_per_cycle=12, start=end, end=end + 45 * DAY, period_sessions=17)
    assert periods(uid) == {start: 22, end: 17}
    db.set_period_sessions(uid, "grupni", 21)                                # the running period, after that uplata
    db.void_last_payment(uid, "grupni", None)
    assert periods(uid) == {start: 21} and plan_of(uid).next_payment == end and plan_of(uid).quota_on(today) == 21
    db.record_payment(uid, "grupni", sessions_per_cycle=12, start=start, end=end + 5 * DAY, period_sessions=30)
    assert periods(uid) == {start: 30} and plan_of(uid).cycle_bounds(today) == (start, end + 5 * DAY)
    db.void_last_payment(uid, "grupni", None)
    assert periods(uid) == {start: 21} and plan_of(uid).cycle_bounds(today) == (start, end)
    db.void_last_payment(uid, "grupni", None)                                # the plan's first: it goes
    assert db.memberships_for(uid) == []
    db.record_payment(uid, "grupni", sessions_per_cycle=12)
    assert plan_of(uid).period_sessions is None


def test_produlji_keeps_a_periods_number_and_its_undo_leaves_it_as_it_is():
    """"Produlji" of a period with its own number keeps the number, the
    trainings added on top (quota = number + extra); a month paid ahead,
    moved on whole, takes its own number to its new first day.
    "Poništi produljenje" leaves the number as it is at that moment, also
    one staff changed after the extension, and the month paid ahead takes
    its own back to its first day of before."""
    today = config.today()
    start, end = today - 10 * DAY, today + 40 * DAY
    later = end + 45 * DAY
    uid = make_user("ivan@test.local")
    db.record_payment(uid, "grupni", sessions_per_cycle=12, start=start, end=end, period_sessions=20)
    db.record_payment(uid, "grupni", sessions_per_cycle=12, start=end, end=later, period_sessions=17)   # paid ahead
    m = db.extend_membership(uid, "grupni", 10, 2)
    assert m.cycle_bounds(today) == (start, end + 10 * DAY) and m.cycle_bounds(end + 10 * DAY) == (end + 10 * DAY, later + 10 * DAY)
    assert periods(uid) == {start: 20, end + 10 * DAY: 17}
    assert (m.quota_on(today), m.quota_on(end + 5 * DAY), m.quota_on(end + 10 * DAY), m.quota_on(later + 10 * DAY)) == (22, 22, 17, 12)
    db.set_period_sessions(uid, "grupni", 15)                                # after the extension: 15 and the 2 added
    assert plan_of(uid).quota_on(today) == 17
    _, m = db.void_last_extension(uid, "grupni", None)
    assert periods(uid) == {start: 15, end: 17} and m.cycle_bounds(today) == (start, end)
    assert (m.quota_on(today), m.quota_on(end), m.quota_on(later)) == (15, 17, 12)


def test_ukloni_drops_the_number_and_stripes_path_neither_sets_nor_clears_one():
    """Stripe's uplata leaves the periods' numbers as they are, the running
    period's and the older ones (after a whole month unpaid it starts afresh
    and still clears none), and gives its own month none. "Ukloni" drops
    them with the row: the plan added again counts its paket."""
    today = config.today()
    start, end = today - 10 * DAY, today + 40 * DAY
    uid = make_user("ivan@test.local")
    db.record_payment(uid, "grupni", sessions_per_cycle=12, start=start, end=end, period_sessions=20)
    m = db.record_payment(uid, "grupni", "stripe", stripe_invoice_id="in_1", stripe_subscription_id="sub_1",
                          sessions_per_cycle=12)
    assert periods(uid) == {start: 20} and m.next_payment == add_month(end) and m.quota_on(end) == 12
    set_membership(uid, "grupni", next_payment=today - 40 * DAY, extended=None)       # a whole month unpaid
    m = db.record_payment(uid, "grupni", "stripe", stripe_invoice_id="in_2", stripe_subscription_id="sub_1",
                          sessions_per_cycle=12)
    assert periods(uid) == {start: 20} and m.next_payment == add_month(today) and m.quota_on(today) == 12
    assert db.remove_membership(uid, "grupni")
    assert db.record_payment(uid, "grupni", sessions_per_cycle=12).period_sessions is None


def test_a_number_below_what_is_booked_cancels_nothing():
    """Lowering a period's number below what is booked in it: no booking
    moves, the count says more used than allowed, and booking's own
    sentence refuses the next one, naming the new number. The paket itself
    stores nothing; a plan by termini, one without a paket, one he does not
    hold and a number out of range are refused, each with its sentence,
    nothing changed."""
    uid = make_user("ivan@test.local")
    db.record_payment(uid, "grupni", sessions_per_cycle=12)
    db.record_payment(uid, "online")
    db.record_payment(uid, "reformer", slots=2)
    now = datetime.now(config.TZ)
    sids = [db.add_oneoff_session("Trening", now + timedelta(days=k), 60, 8, None) for k in (1, 2, 3, 4)]
    for sid in sids[:3]:
        db.book(uid, sid)
    m = db.set_period_sessions(uid, "grupni", 2)
    start, end = m.cycle_bounds(m.last_paid_day(config.today()))
    assert periods(uid) == {start: 2} and db.user_booking_ids(uid, sids) == set(sids[:3])
    assert db.cycle_usage(uid, "grupni") == {"used": 3, "quota": 2, "start": start, "end": end}
    with pytest.raises(db.BookingError) as e:
        db.book(uid, sids[3])
    assert str(e.value).startswith("Iskoristio/la si svih 2 treninga u ciklusu ")
    for plan, n, said in (("reformer", 5, db.NO_PERIOD_SESSIONS_BY_SLOT), ("online", 5, db.NO_PERIOD_SESSIONS_NO_PAKET),
                          ("prehrana", 5, db.NO_PLAN_TO_EXTEND), ("grupni", 0, db.PERIOD_SESSIONS_BAD),
                          ("grupni", 301, db.PERIOD_SESSIONS_BAD)):
        with pytest.raises(db.BookingError) as e:
            db.set_period_sessions(uid, plan, n)
        assert str(e.value) == said and periods(uid) == {start: 2}, plan
    assert db.NO_PERIOD_SESSIONS_BY_SLOT == "Plan po terminima nema broj treninga u razdoblju."
    assert db.NO_PERIOD_SESSIONS_NO_PAKET == "Plan bez paketa nema broj treninga u razdoblju."
    with pytest.raises(db.BookingError) as e:
        db.set_period_sessions(uid + 1000, "grupni", 5)
    assert str(e.value) == db.ACCOUNT_GONE
    assert db.set_period_sessions(uid, "grupni", 12).period_sessions is None          # the paket: nothing
    assert db.set_period_sessions(uid, "grupni", 300).quota_on(config.today()) == 300  # the limit passes


def test_the_periods_number_and_a_booking_of_its_last_place_take_turns():
    """The number's setter (the member's row, then his membership's) and a
    booking that would take the period's last place (the session row, his
    row FOR KEY SHARE, then the membership's) take turns with a third
    connection holding the membership row, in both orders, no deadlock, no
    other error: the number lowered first, the booking is refused with its
    sentence; booked first, it stays, the number lowered after it."""
    uid = make_user("ivan@test.local")
    db.record_payment(uid, "grupni", sessions_per_cycle=12)
    db.set_period_sessions(uid, "grupni", 2)
    now = datetime.now(config.TZ)
    first, last = (db.add_oneoff_session("Trening", now + timedelta(days=k), 60, 8, None) for k in (1, 2))
    db.book(uid, first)
    book, lower = (lambda: db.book(uid, last)), (lambda: db.set_period_sessions(uid, "grupni", 1))
    out = plan_held_while(uid, "grupni", lower, book)                       # lowered first: refused
    assert isinstance(out[0], Membership) and isinstance(out[1], db.BookingError), out
    assert str(out[1]).startswith("Iskoristio/la si svih 1 treninga u ciklusu ") and db.user_booking_ids(uid, [last]) == set()
    db.set_period_sessions(uid, "grupni", 2)
    out = plan_held_while(uid, "grupni", book, lower)                       # booked first: it stays
    assert out[0] is None and isinstance(out[1], Membership), out
    assert db.user_booking_ids(uid, [first, last]) == {first, last} and db.cycle_usage(uid, "grupni")["quota"] == 1


def test_treninga_on_the_page_sets_the_periods_number_and_says_it():
    """/clanarine: a plan with a paket has "Treninga", a pill that opens the
    page's one dialog (#trnDlg, shown by its script alone) with its own
    period now (the cycle of his last paid day), what is used in it and the
    number in force (the paket while it has none of its own), and an
    extension's trainings apart; a plan without a paket and one held by
    termini have none. POST …/treninga (staff alone) sets the number and
    says what the period allows and until when, the search kept; the row
    then says "Treninga u razdoblju: n od N". The paket itself takes the
    line away. Each refusal shows on the page; a member is refused (403),
    an unknown plan 400. The uplata's own field: read for grupni with a
    paket, not read for one without and for termini."""
    make_user("trener@test.local", is_trainer=True)
    ivan, ana = make_user("ivan@test.local"), make_user("ana@test.local")
    db.record_payment(ivan, "grupni", sessions_per_cycle=12)
    db.record_payment(ivan, "online")
    db.record_payment(ivan, "reformer", slots=3)
    t, member = client_for("trener@test.local"), client_for("ivan@test.local")
    here = {"referer": "http://testserver/clanarine?q=ivan"}
    m = plan_of(ivan)
    start, end = m.cycle_bounds(m.last_paid_day(config.today()))
    db.book(ivan, db.add_oneoff_session("Trening", datetime.now(config.TZ) + timedelta(days=1), 60, 8, None))

    def treninga(client=t, **data):
        return client.post(f"/clanarine/{ivan}/treninga", data=data, headers=here, follow_redirects=False)

    page = t.get("/clanarine").text
    mine = member_card(page, "ivan@test.local")
    assert page.count('<dialog id="trnDlg"') == 1 and all("data-treninga hidden" in tag for tag in
                                                          re.findall(r"<button[^>]*data-treninga[^>]*>", page))
    assert [(b["data-action"], b["data-plan"], b["data-label"], b["data-who"], b["data-start"], b["data-end"], b["data-used"],
             b["data-n"], b["data-extra"], b["aria-label"]) for b in pills_of(mine, "data-treninga")] == [
        (f"/clanarine/{ivan}/treninga", "grupni", "Grupni trening", "ivan Test", start.isoformat(), end.isoformat(), "1",
         "12", "0", "Treninga: Grupni trening, ivan Test")]
    assert "Treninga u razdoblju:" not in mine
    r = treninga(plan="grupni", n="18")
    assert r.status_code == 303 and unquote(r.headers["location"]) == (
        f"/clanarine?q=ivan&ok=Grupni trening: 18 treninga u razdoblju do {end:{D}}")
    assert periods(ivan) == {start: 18}
    mine = member_card(t.get("/clanarine").text, "ivan@test.local")
    assert '<div class="hint next-cycle">Treninga u razdoblju: 1 od 18</div>' in mine
    assert [b["data-n"] for b in pills_of(mine, "data-treninga")] == ["18"]
    db.extend_membership(ivan, "grupni", 5, 2)                              # an extension's trainings on top
    mine = member_card(t.get("/clanarine").text, "ivan@test.local")
    assert '<div class="hint next-cycle">Treninga u razdoblju: 1 od 20</div>' in mine
    assert [(b["data-n"], b["data-extra"]) for b in pills_of(mine, "data-treninga")] == [("18", "2")]
    db.void_last_extension(ivan, "grupni", None)
    for data, said in (({"plan": "grupni", "n": "0"}, db.PERIOD_SESSIONS_BAD), ({"plan": "grupni", "n": "301"}, db.PERIOD_SESSIONS_BAD),
                       ({"plan": "grupni", "n": "x"}, db.PERIOD_SESSIONS_BAD), ({"plan": "grupni"}, db.PERIOD_SESSIONS_BAD),
                       ({"plan": "reformer", "n": "5"}, db.NO_PERIOD_SESSIONS_BY_SLOT),
                       ({"plan": "online", "n": "5"}, db.NO_PERIOD_SESSIONS_NO_PAKET),
                       ({"plan": "prehrana", "n": "5"}, db.NO_PLAN_TO_EXTEND)):
        r = treninga(**data)
        assert unquote(r.headers["location"]) == f"/clanarine?q=ivan&error={said}", data
        assert f'<div class="alert" role="alert">\n      <span>{said}</span>' in t.get(r.headers["location"]).text, data
    assert treninga(member, plan="grupni", n="5").status_code == 403
    assert treninga(plan="bogus", n="5").status_code == 400
    assert periods(ivan) == {start: 18}
    r = treninga(plan="grupni", n="12")                                     # the paket: the line goes
    assert unquote(r.headers["location"]) == f"/clanarine?q=ivan&ok=Grupni trening: 12 treninga u razdoblju do {end:{D}}"
    assert plan_of(ivan).period_sessions is None
    assert "Treninga u razdoblju:" not in member_card(t.get("/clanarine").text, "ivan@test.local")

    today = config.today()                                                  # the uplata's own field
    start, end = today - 10 * DAY, today + 40 * DAY
    for sessions, typed, said, kept in (("12", "19", "ok=", {start: 19}), ("12", "500", f"error={db.PERIOD_SESSIONS_BAD}", {}),
                                        ("12", "x", f"error={db.PERIOD_SESSIONS_BAD}", {}), ("", "19", "ok=", {})):
        db.remove_membership(ana, "grupni")
        r = t.post(f"/clanarine/{ana}/uplata", follow_redirects=False, data={
            "plan": "grupni", "sessions": sessions, "start": start.isoformat(), "end": end.isoformat(), "period_sessions": typed})
        assert said in unquote(r.headers["location"]), (sessions, typed, r.headers["location"])
        assert ({x.plan: x for x in db.memberships_for(ana)}.get("grupni") is None
                or plan_of(ana).period_numbers == kept), (sessions, typed)
    r = t.post(f"/clanarine/{ana}/uplata", follow_redirects=False,
               data={"plan": "reformer", "slots": "2", "period_sessions": "19"})
    assert "ok=Reformer: uplata evidentirana" in unquote(r.headers["location"])


def test_a_note_on_an_uplata_is_staffs_alone():
    """"Napomena" (Payment.note): typed with the uplata (its dialog's field,
    any plan), kept as one line, its spaces single; shown to staff under the
    plan the uplata stands on ("Napomena: …", escaped), with a pill
    "Napomena" that opens the page's one dialog (#napDlg) with the uplata
    and its text; POST …/napomena changes it (cut at 200 characters),
    clears it with an empty text, and a second send changes nothing more.
    Refused, with its sentence: another member's uplata, another plan's, an
    uplata undone, none; a member (403). Stripe's path writes none. None of
    the member's pages prints it."""
    make_user("trener@test.local", is_trainer=True)
    ivan, ana = make_user("ivan@test.local"), make_user("ana@test.local")
    t, member = client_for("trener@test.local"), client_for("ivan@test.local")
    here = {"referer": "http://testserver/clanarine?q=ivan"}
    mark = "Platio unaprijed <b>QX7</b>"
    r = t.post(f"/clanarine/{ivan}/uplata", follow_redirects=False,
               data={"plan": "grupni", "sessions": "12", "note": "  Platio   unaprijed\n<b>QX7</b> "})
    assert "ok=" in r.headers["location"]
    p = ledger(ivan)[-1]
    assert p.note == mark
    db.record_payment(ivan, "reformer", slots=2, note="  za reformer ")
    assert ledger(ivan)[-1].note == "za reformer"
    db.record_payment(ana, "grupni", sessions_per_cycle=8)
    page = t.get("/clanarine").text
    mine = member_card(page, "ivan@test.local")
    assert '<div class="hint next-cycle cl-note">Napomena: Platio unaprijed &lt;b&gt;QX7&lt;/b&gt;</div>' in mine
    assert '<div class="hint next-cycle cl-note">Napomena: za reformer</div>' in mine
    assert page.count('<dialog id="napDlg"') == 1
    assert [(b["data-action"], b["data-plan"], b["data-payment"], b["data-paid"], b["data-note"], b["aria-label"])
            for b in pills_of(mine, "data-napomena")] == [
        (f"/clanarine/{ivan}/napomena", "grupni", str(p.id), f"{p.paid_on:{D}}", mark, "Napomena: Grupni trening, ivan Test"),
        (f"/clanarine/{ivan}/napomena", "reformer", str(ledger(ivan)[-1].id), f"{config.today():{D}}", "za reformer",
         "Napomena: Reformer, ivan Test")]
    assert "cl-note" not in member_card(page, "ana@test.local") and len(pills_of(member_card(page, "ana@test.local"), "data-napomena")) == 1

    def napomena(client=t, **data):
        return client.post(f"/clanarine/{ivan}/napomena", data=data, headers=here, follow_redirects=False)

    r = napomena(plan="grupni", payment=str(p.id), note="druga " * 50)
    assert unquote(r.headers["location"]) == f"/clanarine?q=ivan&ok=Grupni trening: napomena uz uplatu od {p.paid_on:{D}} je spremljena."
    assert ledger(ivan)[0].note == ("druga " * 50)[:200].strip() and len(ledger(ivan)[0].note) <= 200
    r = napomena(plan="grupni", payment=str(p.id), note="treća")
    assert napomena(plan="grupni", payment=str(p.id), note="treća").headers["location"] == r.headers["location"]
    assert ledger(ivan)[0].note == "treća"
    other = ledger(ana)[-1].id
    for data in ({"plan": "grupni", "payment": str(other)}, {"plan": "reformer", "payment": str(p.id)},
                 {"plan": "grupni"}, {"plan": "grupni", "payment": "999999"}):
        r = napomena(note="tuđa", **data)
        assert unquote(r.headers["location"]) == f"/clanarine?q=ivan&error={db.NOTE_NO_PAYMENT}", data
    assert db.NOTE_NO_PAYMENT == "Uplata nije pronađena ili je poništena."
    assert (ledger(ivan)[0].note, ledger(ana)[-1].note) == ("treća", None)
    assert napomena(member, plan="grupni", payment=str(p.id), note="moja").status_code == 403
    assert napomena(plan="bogus", payment=str(p.id), note="x").status_code == 400
    r = napomena(plan="grupni", payment=str(p.id), note="   ")
    assert unquote(r.headers["location"]) == f"/clanarine?q=ivan&ok=Grupni trening: napomena uz uplatu od {p.paid_on:{D}} je obrisana."
    assert ledger(ivan)[0].note is None
    db.set_payment_note(ivan, "grupni", p.id, mark)
    db.record_payment(ivan, "grupni", sessions_per_cycle=12)               # a newer one: the line is its (none)
    assert "Platio unaprijed" not in member_card(t.get("/clanarine").text, "ivan@test.local")
    db.void_last_payment(ivan, "grupni", None)                              # undone: the older one's again
    voided = ledger(ivan)[-1].id
    assert "Platio unaprijed" in member_card(t.get("/clanarine").text, "ivan@test.local")
    r = napomena(plan="grupni", payment=str(voided), note="nakon poništenja")
    assert unquote(r.headers["location"]) == f"/clanarine?q=ivan&error={db.NOTE_NO_PAYMENT}"
    assert [x.note for x in ledger(ivan) if x.id == voided] == [None]
    with pytest.raises(ValueError):
        db.record_payment(ivan, "grupni", "stripe", stripe_invoice_id="in_3", stripe_subscription_id="sub_3", note="x")
    db.record_payment(ivan, "online", "stripe", stripe_invoice_id="in_4", stripe_subscription_id="sub_4")
    assert ledger(ivan)[-1].note is None
    for path in ("/", "/moja-clanarina", "/raspored", "/profil", "/karton", "/dvoranski", "/poruke", "/cjenik",
                 "/uplata/grupni", "/uplata/grupni?okvir=1", "/uplata/grupni/podaci?n=12", "/uplata/reformer"):
        r = member.get(path)
        assert r.status_code == 200 and "QX7" not in r.text and "za reformer" not in r.text, path


def test_the_uplata_dialog_carries_the_new_fields_and_the_page_reads_them_at_once():
    """#uplDlg's two fields (10.12.2026): "Treninga u razdoblju", a number
    from 1 to 300 hidden and unsent until the dates leave days over whole
    months (the script's), and "Napomena", at most 200 characters; the
    server's sentence for a number out of range is the dialog's too. The
    page reads the periods' counts and the uplate's notes in one statement
    each: as many statements for three members with a paket, a period of
    their own and a note as for nine."""
    from sqlalchemy import event

    make_user("trener@test.local", is_trainer=True)
    t = client_for("trener@test.local")

    def members(start: int, n: int) -> None:
        for i in range(start, start + n):
            uid = make_user(f"clan{i}@test.local")
            db.record_payment(uid, "grupni", sessions_per_cycle=12, note=f"napomena {i}")
            db.set_period_sessions(uid, "grupni", 14)
            trained(uid, config.today())

    def statements() -> tuple[int, str]:
        seen: list[str] = []

        def count(conn, cursor, statement, *args):
            seen.append(statement)

        t.get("/clanarine")                                                  # anything a first page reads once
        event.listen(db.engine, "before_cursor_execute", count)
        try:
            page = t.get("/clanarine").text
        finally:
            event.remove(db.engine, "before_cursor_execute", count)
        return len(seen), page

    members(0, 3)
    three, page = statements()
    members(3, 6)
    nine, page = statements()
    assert three == nine, (three, nine)
    assert page.count('<div class="hint next-cycle">Treninga u razdoblju: 1 od 14</div>') == 9
    assert page.count('<div class="hint next-cycle cl-note">Napomena: napomena ') == 9
    assert ('<div class="field" id="uplNField" hidden><label for="uplN">Treninga u razdoblju</label>\n'
            '          <input id="uplN" type="number" name="period_sessions" min="1" max="300" step="1"\n'
            '                 inputmode="numeric" required disabled></div>') in page
    assert ('<label for="uplNote">Napomena</label>\n          <input id="uplNote" type="text" name="note" maxlength="200" '
            'autocomplete="off">') in page
    assert '"n_bad": ' + json.dumps(db.PERIOD_SESSIONS_BAD) in page


def test_the_uplatas_message_names_the_number_its_period_got():
    """The message after "Evidentiraj uplatu" (10.12.2026, the review of
    "Treninga u razdoblju": for a renewal paid early nothing on the page
    shows the new period's number until that period begins, so the uplata
    says it at once). Where the period just bought has a number of its own,
    the rule's or the one typed, the message ends ", N treninga u
    razdoblju" ("trening" after 21); a plain month's says nothing more."""
    make_user("trener@test.local", is_trainer=True)
    t = client_for("trener@test.local")
    today = config.today()
    end = db._add_month(today) + timedelta(days=14)
    dates = {"paid_on": today.isoformat(), "start": today.isoformat(), "end": end.isoformat(), "pay_day": end.isoformat()}

    def recorded(email: str, **more) -> str:
        r = t.post(f"/clanarine/{make_user(email)}/uplata", data=dict({"plan": "grupni", "sessions": "12"}, **more),
                   follow_redirects=False)
        return unquote(r.headers["location"])

    by_rule = db.sessions_for_period(12, today, end)
    assert by_rule not in (None, 12)
    said = recorded("ana@test.local", **dates)
    # (the member's words since 15.12.2026: Kraj "vrijedi do", the next payment "najkasnije do")
    assert said.startswith(f"/clanarine?ok=Grupni trening (12 treninga/mj): uplata evidentirana — vrijedi do {end:{D}}, "
                           f"sljedeća uplata najkasnije do {end + 7 * DAY:{D}}"), said
    assert said.endswith(f"{end + 7 * DAY:{D}}, {by_rule} treninga u razdoblju"), said
    assert recorded("iva@test.local", period_sessions="21", **dates).endswith(f"{end + 7 * DAY:{D}}, 21 trening u razdoblju")
    plain = recorded("eva@test.local")
    nxt = db._add_month(today)
    assert plain == (f"/clanarine?ok=Grupni trening (12 treninga/mj): uplata evidentirana — vrijedi do {nxt:{D}}, "
                     f"sljedeća uplata najkasnije do {nxt + 7 * DAY:{D}}")


# The script's copy of the rule against the server's (db.sessions_for_period):
# the brief's examples, two whole months, plain months from the 29th, 30th
# and 31st (February's too, a leap year's), and chained months
RULE_EXAMPLES = ((12, date(2026, 12, 1), date(2027, 1, 15)), (12, date(2026, 12, 1), date(2027, 1, 24)),
                 (12, date(2026, 12, 15), date(2027, 1, 1)), (12, date(2026, 12, 7), date(2027, 1, 15)),
                 (8, date(2026, 12, 7), date(2027, 1, 12)), (12, date(2026, 12, 1), date(2027, 2, 1)),
                 (16, date(2027, 1, 29), date(2027, 2, 28)), (12, date(2027, 1, 30), date(2027, 2, 28)),
                 (8, date(2027, 1, 31), date(2027, 2, 28)), (12, date(2027, 3, 31), date(2027, 4, 30)),
                 (12, date(2028, 2, 29), date(2028, 3, 29)), (12, date(2027, 1, 30), date(2027, 3, 30)),
                 (12, date(2027, 1, 31), date(2027, 3, 28)), (16, date(2027, 2, 10), date(2027, 2, 25)))


def test_treninga_u_razdoblju_in_the_uplata_dialog(server):
    """"Treninga u razdoblju" in "Evidentiraj uplatu" (#uplDlg) on a phone
    (390 dark, 360 light, touch) and a desktop (1280 light): a member's
    grupni with a paket of 12 opens on the rule's dates, a plain month: no
    box (not sent), the line as before. A Kraj that leaves days over a month
    shows it with the rule's number (db.sessions_for_period) and the line
    says it; a new Kraj moves it; typed in, it stays as the dates change;
    two whole months hide it and the line says the paket twice; back, the
    typed number is there. Out of range or empty: the server's sentence,
    "Evidentiraj" waiting. "Neograničeno" and termini have none; the add
    form's grupni with a paket has it. The dialog fits the window, nothing
    past it, every target 32px at least on a phone. At 1280px the script's
    number equals the server's for RULE_EXAMPLES, and sent, the number and
    the note are the uplata's."""
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright

    make_user("trener@test.local", is_trainer=True)
    ivan = make_user("ivan@test.local")
    db.update_profile(ivan, "Aleksandra Magdalena", "Vukovićević Horvatović", date(1990, 1, 1), "")
    db.record_payment(ivan, "grupni", sessions_per_cycle=12)
    db.record_payment(ivan, "reformer", slots=2)
    sara = make_user("sara@test.local")
    today = config.today()
    rule = db.uplata_dates(plan_of(ivan), "grupni", today)                  # a renewal: Kraj, a month on
    problems, errors = [], []

    def check(ok: bool, what: str) -> None:
        if not ok:
            problems.append(what)

    SEEN = r"""() => { const d = document.getElementById('uplDlg'), r = d.getBoundingClientRect();
      const shown = e => e.getBoundingClientRect().height > 0, n = document.getElementById('uplN');
      const els = [...d.querySelectorAll('button, input:not([type=hidden])')].filter(shown);
      return {open: d.open, says: uplSays.textContent, err: uplErr.textContent, go: uplGo.disabled,
        box: shown(uplNField), value: n.value, off: n.disabled,
        small: innerWidth < 600 ? els.filter(e => e.getBoundingClientRect().height < 32).map(e => e.outerHTML.slice(0, 80)) : [],
        out: [...d.querySelectorAll('*')].filter(e => shown(e) && (e.getBoundingClientRect().right > r.right + 1
                  || e.getBoundingClientRect().left < r.left - 1)).map(e => e.outerHTML.slice(0, 90)),
        fits: r.left >= 0 && r.right <= innerWidth,
        overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth}; }"""

    def set_day(pg, field: str, day: date) -> None:
        """A day set as the calendar's pick sets it (its value, then input and change)."""
        pg.evaluate("([id, v]) => { const el = document.getElementById(id); el.value = v;"
                    " el.dispatchEvent(new Event('input', {bubbles: true})); el.dispatchEvent(new Event('change', {bubbles: true})); }",
                    [field, day.isoformat()])

    def number(seen: dict) -> int | None:
        """The period's number as the dialog has it: the box's, else the line's."""
        if seen["box"]:
            return int(seen["value"])
        said = re.search(r", ([0-9]+) treninga? u razdoblju$", seen["says"])
        return int(said.group(1)) if said else None

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for w, h, theme in ((390, 844, "dark"), (360, 740, "light"), (1280, 900, "light")):
            where, phone = f"[{w}px {theme}]", w < 600
            ctx = browser.new_context(viewport={"width": w, "height": h}, has_touch=phone, is_mobile=phone)
            pg = ctx.new_page()
            pg.on("pageerror", lambda e, where=where: errors.append(f"{where}: {e}"))
            sent = []
            pg.on("request", lambda r: sent.append(r.post_data or "") if r.method == "POST" and "/uplata" in r.url else None)
            pg.goto(server + "/login")
            pg.evaluate(f"() => {{ localStorage.setItem('qmt-theme', '{theme}'); localStorage.setItem('qmt-a2hs', 'installed'); }}")
            pg.fill("main input[name=email]", "trener@test.local"); pg.fill("main input[name=password]", "lozinka123")
            pg.click("main button[type=submit]"); pg.wait_for_load_state("networkidle")
            pg.goto(server + "/clanarine"); pg.wait_for_load_state("networkidle"); pg.evaluate("document.fonts.ready")
            press = (lambda loc: loc.tap()) if phone else (lambda loc: loc.click())
            row = f'form.cl-pay[action="/clanarine/{ivan}/uplata"]'
            press(pg.locator(f"{row}[data-by=month] button[type=submit]"))
            seen = pg.evaluate(SEEN)
            check(seen["open"] and not seen["box"] and seen["off"] and not seen["err"] and not seen["go"]
                  and seen["says"] == f"Uplata produljuje do {rule[2]:{D}} (sljedeća uplata najkasnije do {rule[2] + 7 * DAY:{D}})",
                  f"{where} opened: {seen}")
            longer = rule[2] + 14 * DAY
            n14 = db.sessions_for_period(12, rule[1], longer)
            set_day(pg, "uplEnd", longer)                                                 # days over a month: the box
            seen = pg.evaluate(SEEN)
            check(seen["box"] and not seen["off"] and seen["value"] == str(n14) and not seen["err"] and not seen["go"]
                  and seen["says"] == f"Uplata produljuje do {longer:{D}} (sljedeća uplata najkasnije do {longer + 7 * DAY:{D}}), {n14} treninga u razdoblju",
                  f"{where} the box: {seen}")
            check(seen["fits"] and not seen["small"] and not seen["out"] and not seen["overflow"], f"{where} the dialog: {seen}")
            set_day(pg, "uplEnd", rule[2] + 20 * DAY)                                     # it follows Kraj
            seen = pg.evaluate(SEEN)
            check(seen["value"] == str(db.sessions_for_period(12, rule[1], rule[2] + 20 * DAY)), f"{where} it follows: {seen}")
            pg.fill("#uplN", "25")                                                        # typed in: it stays
            set_day(pg, "uplEnd", rule[2] + 10 * DAY)
            seen = pg.evaluate(SEEN)
            check(seen["value"] == "25" and seen["says"].endswith(", 25 treninga u razdoblju") and not seen["go"],
                  f"{where} typed: {seen}")
            set_day(pg, "uplEnd", add_month(rule[2]))                                     # two whole months: no box
            seen = pg.evaluate(SEEN)
            check(not seen["box"] and seen["off"] and seen["says"].endswith(", 24 treninga u razdoblju") and not seen["go"],
                  f"{where} two months: {seen}")
            set_day(pg, "uplEnd", rule[2] + 10 * DAY)
            check(pg.evaluate(SEEN)["value"] == "25", f"{where} the typed number back: {pg.evaluate(SEEN)}")
            for bad in ("0", "301", ""):
                pg.fill("#uplN", bad)
                seen = pg.evaluate(SEEN)
                check(seen["err"] == db.PERIOD_SESSIONS_BAD and seen["go"], f"{where} {bad!r}: {seen}")
            pg.fill("#uplN", "25")
            check(not pg.evaluate(SEEN)["err"] and not pg.evaluate(SEEN)["go"], f"{where} 25 again")
            pg.keyboard.press("Escape")
            check(not pg.evaluate(SEEN)["open"] and not sent, f"{where} Escape: {sent}")
            if phone:
                pg.locator(f'{row} select[name="sessions"]').select_option("")             # neograničeno: none
                press(pg.locator(f"{row}[data-by=month] button[type=submit]"))
                set_day(pg, "uplEnd", longer)
                seen = pg.evaluate(SEEN)
                check(not seen["box"] and seen["off"] and "u razdoblju" not in seen["says"], f"{where} neograničeno: {seen}")
                pg.keyboard.press("Escape")
                slot_form = pg.locator(f"{row}[data-by=slots]")                            # termini: none
                slot_form.locator("input[name=slots]").fill("2")
                press(slot_form.locator("button[type=submit]"))
                seen = pg.evaluate(SEEN)
                check(seen["open"] and not seen["box"] and seen["off"], f"{where} termini: {seen}")
                pg.keyboard.press("Escape")
                add = pg.locator(f'form.cl-add[action="/clanarine/{sara}/uplata"]')        # a new plan's paket of 8
                add.locator('select[name="plan"]').select_option("grupni")
                add.locator('select[name="sessions"]').select_option("8")
                press(add.locator("button[type=submit]"))
                set_day(pg, "uplEnd", add_month(today) + 5 * DAY)
                seen = pg.evaluate(SEEN)
                n = db.sessions_for_period(8, today, add_month(today) + 5 * DAY)
                check(seen["box"] and seen["value"] == str(n) and seen["says"].startswith(f"Nova članarina od {today:{D}}")
                      and seen["says"].endswith(f", {n} treninga u razdoblju"), f"{where} a new plan: {seen}")
                pg.keyboard.press("Escape")
            else:
                for paket, start, end in RULE_EXAMPLES:                                   # the script's rule is the server's
                    pg.locator(f'{row} select[name="sessions"]').select_option(str(paket))
                    press(pg.locator(f"{row}[data-by=month] button[type=submit]"))
                    set_day(pg, "uplStart", start)
                    set_day(pg, "uplEnd", end)
                    got, want = number(pg.evaluate(SEEN)), db.sessions_for_period(paket, start, end)
                    check(got == want, f"{where} {paket} for {start}–{end}: the script {got}, the server {want}")
                    pg.keyboard.press("Escape")
                pg.locator(f'{row} select[name="sessions"]').select_option("12")
                press(pg.locator(f"{row}[data-by=month] button[type=submit]"))
                set_day(pg, "uplEnd", longer)
                pg.fill("#uplN", "19")
                pg.fill("#uplNote", "  Platio za   45 dana  ")
                with pg.expect_navigation():
                    press(pg.locator("#uplGo"))
                pg.wait_for_load_state("networkidle")
                flash = pg.locator(".alert.ok").inner_text()
                check(flash.startswith(f"Grupni trening (12 treninga/mj): uplata evidentirana — vrijedi do {longer:{D}}")
                      and periods(ivan) == {rule[1]: 19} and ledger(ivan)[-1].note == "Platio za 45 dana" and len(sent) == 1
                      and "period_sessions=19" in sent[0], f"{where} sent: {flash!r} {periods(ivan)} {sent}")
            ctx.close()
        browser.close()
    print("\n".join(problems + errors))
    assert not problems and not errors, f"{len(problems + errors)} problems, listed above"


def test_treninga_and_napomena_in_a_browser(server):
    """The row's "Treninga" and "Napomena" on a phone (390 dark, 360 light,
    touch) and a desktop (1280 dark): each pill shown by the script opens
    its dialog for its own plan: "Treninga" with the period's dates, the
    number in force and "Iskorišteno 2 od 20."; a number below what is used
    says nothing is cancelled and no more are booked; one out of range keeps
    the line. "Napomena" with the uplata's day and its text. "Odustani",
    Escape, ✕ and the backdrop close them with nothing sent. Nothing past a
    dialog or the window, every target 32px at least on a phone; on a phone
    the row's pills wrap, each at least 40px tall, nothing scrolls sideways.
    Sent (1280px): the number and the note, the row's two lines saying
    them."""
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright

    make_user("trener@test.local", is_trainer=True)
    ivan = make_user("ivan@test.local")
    db.update_profile(ivan, "Aleksandra Magdalena", "Vukovićević Horvatović", date(1990, 1, 1), "")
    today = config.today()
    start, end = today - 10 * DAY, today + 40 * DAY
    db.record_payment(ivan, "grupni", sessions_per_cycle=12, start=start, end=end, period_sessions=20, note="Prva napomena")
    db.record_payment(ivan, "online")
    trained(ivan, today - DAY, today - 2 * DAY)
    paid = ledger(ivan)[0]
    problems, errors = [], []

    def check(ok: bool, what: str) -> None:
        if not ok:
            problems.append(what)

    SEEN = r"""id => { const d = document.getElementById(id), r = d.getBoundingClientRect(), k = id.slice(0, 3);
      const shown = e => e.getBoundingClientRect().height > 0, text = s => document.getElementById(k + s).textContent;
      const field = d.querySelector('.upl-fields input');
      const els = [...d.querySelectorAll('button, input:not([type=hidden])')].filter(shown);
      return {open: d.open, what: text('What'), who: text('Who'), when: text('When'), value: field.value,
        says: k === 'trn' ? text('Says') : '',
        small: innerWidth < 600 ? els.filter(e => { const b = e.getBoundingClientRect(); return b.height < 32 || b.width < 32; })
                                         .map(e => e.outerHTML.slice(0, 80)) : [],
        out: [...d.querySelectorAll('*')].filter(e => shown(e) && (e.getBoundingClientRect().right > r.right + 1
                  || e.getBoundingClientRect().left < r.left - 1)).map(e => e.outerHTML.slice(0, 90)),
        fits: r.left >= 0 && r.right <= innerWidth && r.top >= 0 && r.bottom <= innerHeight,
        overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth}; }"""
    PILLS = r"""() => [...document.querySelectorAll('tr:has(button[data-treninga]) .cl-quiet > *')].map(e => {
      const el = e.matches('button') ? e : e.querySelector('button'), b = el.getBoundingClientRect();
      return [el.textContent.trim(), Math.round(b.height), Math.round(b.left), Math.round(b.right)]; })"""

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for w, h, theme in ((390, 844, "dark"), (360, 740, "light"), (1280, 900, "dark")):
            where, phone = f"[{w}px {theme}]", w < 600
            ctx = browser.new_context(viewport={"width": w, "height": h}, has_touch=phone, is_mobile=phone)
            pg = ctx.new_page()
            pg.on("pageerror", lambda e, where=where: errors.append(f"{where}: {e}"))
            sent = []
            pg.on("request", lambda r: sent.append(r.url) if r.method == "POST" and "/clanarine/" in r.url else None)
            pg.goto(server + "/login")
            pg.evaluate("t => localStorage.setItem('qmt-theme', t)", theme)
            pg.fill("main input[name=email]", "trener@test.local"); pg.fill("main input[name=password]", "lozinka123")
            pg.click("main button[type=submit]"); pg.wait_for_load_state("networkidle")
            pg.goto(server + "/clanarine"); pg.wait_for_load_state("networkidle"); pg.evaluate("document.fonts.ready")
            press = (lambda loc: loc.tap()) if phone else (lambda loc: loc.click())
            trn, nap = pg.locator('button[data-treninga][data-plan="grupni"]'), pg.locator('button[data-napomena][data-plan="grupni"]')
            check(trn.is_visible() and nap.is_visible() and pg.locator('button[data-napomena][data-plan="online"]').is_visible()
                  and pg.locator('button[data-treninga][data-plan="online"]').count() == 0, f"{where} the pills")
            pills = pg.evaluate(PILLS)                          # the new two at the height of the pills beside them
            check(all(h >= (40 if phone else 30) and left >= 0 and right <= w for _, h, left, right in pills)
                  and len({h for name, h, *_ in pills if name in ("Produlji", "Odgodi uplatu", "Treninga", "Napomena")}) == 1
                  and {"Treninga", "Napomena"} <= {name for name, *_ in pills}
                  and pg.evaluate(SEEN, "trnDlg")["overflow"] == 0, f"{where} the row's pills: {pills}")
            press(trn)
            seen = pg.evaluate(SEEN, "trnDlg")
            check(seen["open"] and (seen["what"], seen["who"]) == ("Grupni trening", "Aleksandra Magdalena Vukovićević Horvatović")
                  and seen["when"] == f"Razdoblje od {start:{D}} do {end:{D}}" and seen["value"] == "20"
                  and seen["says"] == "Iskorišteno 2 od 20.", f"{where} Treninga opened: {seen}")
            check(seen["fits"] and not seen["small"] and not seen["out"] and not seen["overflow"], f"{where} Treninga's dialog: {seen}")
            pg.fill("#trnN", "1")
            below = "Iskorišteno 2 od 1. Ništa se ne otkazuje, ali do kraja razdoblja član ne može rezervirati nove treninge."
            check(pg.evaluate(SEEN, "trnDlg")["says"] == below, f"{where} below what is used: {pg.evaluate(SEEN, 'trnDlg')}")
            pg.fill("#trnN", "0")                                                          # out of range: the line stays
            check(pg.evaluate(SEEN, "trnDlg")["says"] == below, f"{where} out of range")
            press(pg.locator("[data-trn-close]"))
            check(not pg.evaluate(SEEN, "trnDlg")["open"], f"{where} Odustani")
            press(trn)
            pg.keyboard.press("Escape")
            check(not pg.evaluate(SEEN, "trnDlg")["open"], f"{where} Escape")
            press(trn)
            press(pg.locator("#trnDlg .fb-x button"))
            check(not pg.evaluate(SEEN, "trnDlg")["open"], f"{where} the ✕")
            press(nap)
            seen = pg.evaluate(SEEN, "napDlg")
            check(seen["open"] and (seen["what"], seen["who"]) == ("Grupni trening", "Aleksandra Magdalena Vukovićević Horvatović")
                  and seen["when"] == f"Uplata od {paid.paid_on:{D}}" and seen["value"] == "Prva napomena", f"{where} Napomena opened: {seen}")
            check(seen["fits"] and not seen["small"] and not seen["out"] and not seen["overflow"], f"{where} Napomena's dialog: {seen}")
            if phone:
                pg.touchscreen.tap(4, 4)                                                   # the backdrop
            else:
                pg.mouse.click(4, 4)
            check(not pg.evaluate(SEEN, "napDlg")["open"], f"{where} the backdrop")
            press(nap)
            press(pg.locator("[data-nap-close]"))
            check(not pg.evaluate(SEEN, "napDlg")["open"] and not sent, f"{where} nothing sent: {sent}")
            if not phone:
                press(trn)
                pg.fill("#trnN", "22")
                with pg.expect_navigation():
                    press(pg.locator("#trnForm [type=submit]"))
                pg.wait_for_load_state("networkidle")
                flash, row = pg.locator(".alert.ok").inner_text(), pg.locator(".cl-card").first.inner_text()
                check(flash == f"Grupni trening: 22 treninga u razdoblju do {end:{D}}" and "Treninga u razdoblju: 2 od 22" in row
                      and periods(ivan) == {start: 22}, f"{where} Treninga sent: {flash!r}")
                press(pg.locator('button[data-napomena][data-plan="grupni"]'))
                pg.fill("#napText", "Druga napomena")
                with pg.expect_navigation():
                    press(pg.locator("#napForm [type=submit]"))
                pg.wait_for_load_state("networkidle")
                flash, row = pg.locator(".alert.ok").inner_text(), pg.locator(".cl-card").first.inner_text()
                check(flash == f"Grupni trening: napomena uz uplatu od {paid.paid_on:{D}} je spremljena."
                      and "Napomena: Druga napomena" in row and ledger(ivan)[0].note == "Druga napomena" and len(sent) == 2,
                      f"{where} Napomena sent: {flash!r} {sent}")
            ctx.close()
        browser.close()
    print("\n".join(problems + errors))
    assert not problems and not errors, f"{len(problems + errors)} problems, listed above"
