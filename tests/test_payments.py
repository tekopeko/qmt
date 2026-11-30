"""Stripe subscriptions: signed webhooks grant months idempotently; checkout
and portal hand off; nothing works without configuration."""

from __future__ import annotations

import json
import os
import time
from datetime import timedelta
from decimal import Decimal

os.environ["DATABASE_URL"] = "postgresql+psycopg:///qmt_test"
os.environ["ALLOWED_EMAILS"] = "ivan@test.local,ana@test.local"
os.environ["OWNER_EMAIL"] = "trener@test.local"

import pytest
import stripe
from fastapi.testclient import TestClient

from qmt import auth, config, copy, db, payments
from qmt.models import Base, Membership, Payment
from qmt.web.app import app

SECRET = "whsec_test_secret"


@pytest.fixture(autouse=True)
def clean_db():
    Base.metadata.drop_all(db.engine)
    Base.metadata.create_all(db.engine)
    payments._price_cache = (0.0, {})
    yield


@pytest.fixture
def stripe_on(monkeypatch):
    """Configured Stripe with the network calls stubbed out."""
    monkeypatch.setattr(config, "STRIPE_SECRET_KEY", "sk_test_x")
    monkeypatch.setattr(config, "STRIPE_WEBHOOK_SECRET", SECRET)
    monkeypatch.setattr(config, "STRIPE_PRICES", {**{p: "" for p in config.STRIPE_PRICES},
                                                  "online": "price_online"})
    monkeypatch.setattr(config, "STRIPE_TIER_PRICES",
                        {"grupni": {8: "price_g8", 12: "price_g12", 16: "price_g16"}})
    subs: dict[str, dict] = {}
    calls = {"customers": 0, "checkouts": [], "portals": 0}

    # real StripeObjects, not dicts: stripe-python 15 objects are not mappings,
    # and the handler once crashed on exactly that difference
    monkeypatch.setattr(stripe.Subscription, "retrieve",
                        staticmethod(lambda sid, **kw: stripe.Subscription.construct_from(subs[sid], "sk_test_x")))

    def sub_modify(sid, **kw):
        calls.setdefault("modify", []).append((sid, kw))
        subs[sid]["metadata"] = kw.get("metadata", subs[sid].get("metadata"))
        return stripe.Subscription.construct_from(subs[sid], "sk_test_x")
    monkeypatch.setattr(stripe.Subscription, "modify", staticmethod(sub_modify))
    amounts = {"price_online": 5500, "price_g8": 6000, "price_g12": 7000, "price_g16": 8000}
    monkeypatch.setattr(stripe.Price, "retrieve", staticmethod(
        lambda pid, **kw: {"unit_amount": amounts[pid], "currency": "eur", "recurring": {"interval": "month"}}))

    def customer_create(**kw):
        calls["customers"] += 1
        return {"id": f"cus_{calls['customers']}"}
    monkeypatch.setattr(stripe.Customer, "create", staticmethod(customer_create))

    def checkout_create(**kw):
        calls["checkouts"].append(kw)
        return {"url": "https://checkout.stripe.com/c/pay/test"}
    monkeypatch.setattr(stripe.checkout.Session, "create", staticmethod(checkout_create))

    def portal_create(**kw):
        calls["portals"] += 1
        calls["portal_kw"] = kw
        return {"url": "https://billing.stripe.com/p/session/test"}
    monkeypatch.setattr(stripe.billing_portal.Session, "create", staticmethod(portal_create))
    return {"subs": subs, "calls": calls}


def make_user(email: str) -> int:
    from datetime import date
    u = db.create_user(email, email.split("@")[0], auth.hash_password("lozinka123"))
    db.mark_email_verified(email)
    db.update_profile(u.id, email.split("@")[0], "Test", date(1990, 1, 1), "")
    return u.id


def client_for(email: str) -> TestClient:
    c = TestClient(app)
    r = c.post("/login", data={"email": email, "password": "lozinka123"}, follow_redirects=False)
    assert r.status_code == 303, "login failed"
    return c


def signed(event: dict, secret: str = SECRET) -> tuple[bytes, str]:
    """A payload + Stripe-Signature header exactly as Stripe would send it."""
    payload = json.dumps(event).encode()
    ts = int(time.time())
    sig = stripe.WebhookSignature._compute_signature(f"{ts}.{payload.decode()}", secret)
    return payload, f"t={ts},v1={sig}"


def invoice_paid(inv_id: str, sub_id: str, cents: int = 5000, new_shape: bool = True) -> dict:
    inv = {"id": inv_id, "amount_paid": cents,
           "lines": {"data": [{"price": {"id": "price_g12"}}]}}
    if new_shape:      # 2025+ API: subscription under parent.subscription_details
        inv["parent"] = {"subscription_details": {"subscription": sub_id}}
    else:              # classic shape
        inv["subscription"] = sub_id
    return {"type": "invoice.paid", "data": {"object": inv}}


def post_event(event: dict, secret: str = SECRET):
    payload, header = signed(event, secret)
    return TestClient(app).post("/stripe/webhook", content=payload,
                                headers={"stripe-signature": header,
                                         "content-type": "application/json"})


# ---------- webhook ----------

def test_webhook_refuses_bad_signature_and_unconfigured(stripe_on, monkeypatch):
    ivan = make_user("ivan@test.local")
    stripe_on["subs"]["sub_1"] = {"id": "sub_1", "metadata": {"qmt_user_id": str(ivan), "qmt_plan": "grupni"}}
    r = post_event(invoice_paid("in_1", "sub_1"), secret="whsec_wrong")
    assert r.status_code == 400
    assert db.active_plan_kinds(ivan) == set()           # nothing granted

    monkeypatch.setattr(config, "STRIPE_SECRET_KEY", "")
    assert post_event(invoice_paid("in_1", "sub_1")).status_code == 503


def test_invoice_paid_grants_a_month_exactly_once(stripe_on):
    ivan = make_user("ivan@test.local")
    stripe_on["subs"]["sub_1"] = {"id": "sub_1", "metadata": {"qmt_user_id": str(ivan), "qmt_plan": "grupni"}}

    r = post_event(invoice_paid("in_1", "sub_1"))
    assert r.status_code == 200 and r.text.startswith("paid")
    assert db.active_plan_kinds(ivan) == {"grupni"}
    m = db.memberships_for(ivan)[0]
    assert m.stripe_subscription_id == "sub_1" and m.auto_renew
    first_due = m.next_payment
    with db.session_scope() as s:
        p = s.query(Payment).one()
        assert (p.method, p.amount_eur, p.stripe_invoice_id) == ("stripe", Decimal("50.00"), "in_1")

    # Stripe redelivers — same invoice id → no second month, no second ledger row
    assert post_event(invoice_paid("in_1", "sub_1")).status_code == 200
    assert db.memberships_for(ivan)[0].next_payment == first_due
    with db.session_scope() as s:
        assert s.query(Payment).count() == 1

    # next month's invoice (classic API shape) extends from the due date
    assert post_event(invoice_paid("in_2", "sub_1", new_shape=False)).status_code == 200
    m = db.memberships_for(ivan)[0]
    assert m.next_payment > first_due
    assert m.next_payment == db._add_month(first_due)


def test_invoice_tier_comes_from_the_price_metadata_only_as_fallback(stripe_on):
    ivan = make_user("ivan@test.local")

    def paid(inv, sub, price, cents):
        ev = invoice_paid(inv, sub, cents=cents)
        ev["data"]["object"]["lines"]["data"][0]["price"]["id"] = price
        post_event(ev)
        return db.memberships_for(ivan)[0].sessions_per_cycle

    # price and metadata agree
    stripe_on["subs"]["sub_t"] = {"id": "sub_t", "metadata": {"qmt_user_id": str(ivan), "qmt_plan": "grupni",
                                                            "qmt_sessions": "8"}}
    assert paid("in_t", "sub_t", "price_g8", 6000) == 8
    # metadata is stale (a switch happened) — the price wins
    assert paid("in_t2", "sub_t", "price_g16", 8000) == 16
    # hand-made in the dashboard, no plan in metadata — the price alone resolves it
    stripe_on["subs"]["sub_h"] = {"id": "sub_h", "metadata": {"qmt_user_id": str(ivan)}}
    assert paid("in_h", "sub_h", "price_g12", 7000) == 12
    # a price we do not know, but metadata does: metadata is the fallback
    stripe_on["subs"]["sub_m"] = {"id": "sub_m", "metadata": {"qmt_user_id": str(ivan), "qmt_plan": "grupni",
                                                            "qmt_sessions": "8"}}
    assert paid("in_m", "sub_m", "price_unknown", 6000) == 8


def test_cash_plan_taken_over_by_subscription_extends_from_due_date(stripe_on):
    ivan = make_user("ivan@test.local")
    db.record_payment(ivan, "grupni")                    # cash today
    due = db.memberships_for(ivan)[0].next_payment
    stripe_on["subs"]["sub_9"] = {"id": "sub_9", "metadata": {"qmt_user_id": str(ivan), "qmt_plan": "grupni"}}
    post_event(invoice_paid("in_9", "sub_9"))
    m = db.memberships_for(ivan)[0]
    assert m.next_payment == db._add_month(due)          # not shortened
    assert m.stripe_subscription_id == "sub_9"


def test_an_invoice_paid_in_the_grace_week_buys_the_month_from_the_due_date(stripe_on):
    """The webhook records through db.record_payment, so the fixed month
    (29.10.2026) holds for a card as for cash: a charge that lands after the
    due date, in the grace week, extends from the due date, not from the day
    it was paid."""
    ivan = make_user("ivan@test.local")
    db.record_payment(ivan, "grupni")
    due = config.today() - timedelta(days=5)
    with db.session_scope() as s:
        s.query(Membership).filter_by(user_id=ivan, plan="grupni").one().next_payment = due
    stripe_on["subs"]["sub_g"] = {"id": "sub_g", "metadata": {"qmt_user_id": str(ivan), "qmt_plan": "grupni"}}
    assert post_event(invoice_paid("in_g", "sub_g")).status_code == 200
    m = db.memberships_for(ivan)[0]
    assert m.next_payment == db._add_month(due) and m.stripe_subscription_id == "sub_g"


def test_cancel_and_delete_keep_paid_time_but_stop_renewing(stripe_on):
    ivan = make_user("ivan@test.local")
    stripe_on["subs"]["sub_1"] = {"id": "sub_1", "metadata": {"qmt_user_id": str(ivan), "qmt_plan": "grupni"}}
    post_event(invoice_paid("in_1", "sub_1"))

    r = post_event({"type": "customer.subscription.updated",
                    "data": {"object": {"id": "sub_1", "cancel_at_period_end": True}}})
    assert r.text == "updated"
    m = db.memberships_for(ivan)[0]
    assert m.cancel_at_period_end and not m.auto_renew
    page = client_for("ivan@test.local").get("/moja-clanarina").text
    assert '<span class="chip off"><span class="t">otkazana · vrijedi do kraja</span></span>' in page
    assert f'<span class="t">Pretplata je otkazana i vrijedi do</span> {m.dospijece:%-d.%-m.%Y.}</p>' in page

    r = post_event({"type": "customer.subscription.deleted", "data": {"object": {"id": "sub_1"}}})
    assert r.text == "deleted"
    m = db.memberships_for(ivan)[0]
    assert m.stripe_subscription_id is None
    assert db.active_plan_kinds(ivan) == {"grupni"}      # the paid month stays valid


def test_unknown_user_or_plan_is_ignored(stripe_on):
    stripe_on["subs"]["sub_x"] = {"id": "sub_x", "metadata": {"qmt_user_id": "999", "qmt_plan": "grupni"}}
    r = post_event(invoice_paid("in_x", "sub_x"))
    assert r.status_code == 200 and r.text.startswith("ignored")
    ivan = make_user("ivan@test.local")
    stripe_on["subs"]["sub_y"] = {"id": "sub_y", "metadata": {"qmt_user_id": str(ivan), "qmt_plan": "nema"}}
    ev = invoice_paid("in_y", "sub_y")
    ev["data"]["object"]["lines"]["data"][0]["price"]["id"] = "price_unknown"
    r = post_event(ev)
    assert r.text.startswith("ignored")
    with db.session_scope() as s:
        assert s.query(Payment).count() == 0 and s.query(Membership).count() == 0


# ---------- checkout / portal / moja-clanarina ----------

def test_checkout_creates_one_customer_and_hands_off(stripe_on):
    ivan = make_user("ivan@test.local")
    c = client_for("ivan@test.local")
    # tiered plan without a tier: refused, nothing created
    r = c.post("/placanje/grupni", follow_redirects=False)
    assert r.status_code == 303 and "Odaberi" in r.headers["location"]
    assert stripe_on["calls"]["checkouts"] == []

    r = c.post("/placanje/grupni", data={"sessions": "12"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("https://checkout.stripe.com/")
    kw = stripe_on["calls"]["checkouts"][0]
    assert kw["mode"] == "subscription"
    assert kw["subscription_data"]["metadata"] == {"qmt_user_id": str(ivan), "qmt_plan": "grupni",
                                                   "qmt_sessions": "12"}
    assert kw["line_items"] == [{"price": "price_g12", "quantity": 1}]
    assert db.get_user(ivan).stripe_customer_id == "cus_1"
    # Stripe rejects any non-ASCII byte in these URLs — the Croatian success
    # message once went in raw and every checkout failed
    for key in ("success_url", "cancel_url"):
        assert kw[key].isascii(), kw[key]
        assert kw[key].startswith("http"), kw[key]
    # back from Stripe: the member's plans page (paid: the ok flash; given up:
    # the plan's card)
    assert "/moja-clanarina?ok=" in kw["success_url"]
    assert kw["cancel_url"].endswith("/moja-clanarina#plan-grupni")

    c.post("/placanje/online", follow_redirects=False)   # flat plan: no tier needed
    assert stripe_on["calls"]["customers"] == 1         # second plan reuses the customer
    assert stripe_on["calls"]["checkouts"][1]["customer"] == "cus_1"
    assert stripe_on["calls"]["checkouts"][1]["subscription_data"]["metadata"]["qmt_sessions"] == ""
    # a QMove card's form names its tier (21.10.2026): accepted and ignored,
    # one flat online Price until go-live (DEPLOY.md), so the same checkout
    r = c.post("/placanje/online", data={"tier": "elite"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("https://checkout.stripe.com/")
    first, tiered = stripe_on["calls"]["checkouts"][1], stripe_on["calls"]["checkouts"][2]
    assert (tiered["line_items"], tiered["subscription_data"]) == (first["line_items"], first["subscription_data"])

    # a plan without a price is not sellable; a stranger is sent to login
    assert "platiti+karticom" in c.post("/placanje/prehrana", follow_redirects=False).headers["location"]
    assert TestClient(app).post("/placanje/grupni", follow_redirects=False).headers["location"].startswith("/login")


def test_no_double_subscription_and_portal_needs_a_customer(stripe_on):
    ivan = make_user("ivan@test.local")
    stripe_on["subs"]["sub_1"] = {"id": "sub_1", "metadata": {"qmt_user_id": str(ivan), "qmt_plan": "grupni"}}
    post_event(invoice_paid("in_1", "sub_1"))
    c = client_for("ivan@test.local")
    assert "postoji" in c.post("/placanje/grupni", follow_redirects=False).headers["location"]

    # never checked out through us → no customer → no portal
    assert "/moja-clanarina?error" in c.post("/placanje/portal", follow_redirects=False).headers["location"]
    db.set_stripe_customer(ivan, "cus_7")
    r = c.post("/placanje/portal", follow_redirects=False)
    assert r.headers["location"].startswith("https://billing.stripe.com/")
    assert stripe_on["calls"]["portal_kw"]["return_url"].endswith("/moja-clanarina")


def test_cjenik_shows_the_owners_prices_stripe_or_not(stripe_on, monkeypatch):
    """Cjenik's prices ("Dodaj plan" until the night of 30.11.2026) are the owner's text, the price slots, Stripe
    configured or not (18.10.2026). Stripe has online at 55 € and grupni's
    tiers at 60 / 70 / 80 €: online still says 50 € and 55 € is nowhere;
    grupni says its slots and its text (the note under its price until
    21.10.2026 is a line of it). Since 30.11.2026 no card here starts a
    checkout by itself, Stripe or not: a QMove tier's button opens its
    confirmation, with the two boxes before any payment, and a plan paid to
    the account its payment window."""
    make_user("ivan@test.local")
    r = client_for("ivan@test.local").get("/cjenik")
    assert r.status_code == 200
    page = r.text
    online, grupni = _card(page, "online"), _card(page, "grupni")
    assert "50 € / mjesečno" in _text(online)
    assert "55 €" not in page and "55,00 €" not in page             # Stripe's online price: nowhere
    assert "60–80 € / paket Bazna cijena na 10.9.2026. : 60–80 € na upit Satni termini" in _text(grupni)  # its slots, monthly
                                                                    # (its bazna cijena under it) and yearly, then its text
    assert "8, 12 ili 16 treninga" in _text(grupni)                  # (its old note a line of it)
    for tier, key in (("start", "online"), ("pro", "online-pro"), ("elite", "online-elite")):
        card = _card(page, key)                                     # every QMove tier: its own confirmation
        assert f'href="/pretplata/{tier}" data-window="period"><span class="t">Odaberi plan →</span></a>' in card, tier
        assert "/placanje/" not in card and "Pretplati se karticom" not in card, tier
    assert "8, 12, 16 treninga mjesečno" not in _text(page)          # not the hint built from Stripe's tiers
    assert 'href="/uplata/grupni" data-window=""><span class="t">Odaberi plan →</span></a>' in grupni
    assert "/placanje/" not in grupni and "70 €" not in _text(grupni)   # paid to the account: no checkout, no Stripe amount
    assert "35 € / trening" in _text(page)
    assert ("od 3 € / mjesečno Bazna cijena na 10.9.2026. : od 3 € na upit 3 € uz dvoranu ( Bazna cijena na 10.9.2026. : 3 &nbsp;€) , "
            "5 € uz online ( Bazna cijena na 10.9.2026. : 5 &nbsp;€)") in _text(page)   # prehrana: the MojiMakrosi add-on, 3 or 5 €

    monkeypatch.setattr(config, "STRIPE_SECRET_KEY", "")   # unconfigured: the same prices, no card
    payments._price_cache = (0.0, {})
    r = client_for("ivan@test.local").get("/cjenik")
    assert r.status_code == 200, r.text[-400:]
    page = r.text
    assert "Pretplati se" not in page and 'name="sessions"' not in page
    assert "50 € / mjesečno" in _text(page) and "60–80 € / paket" in _text(page)   # the shop's numbers
    assert "Za upis se javi treneru" in page              # the cash-only copy


def _text(html: str) -> str:
    import re
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def _card(page: str, key: str) -> str:
    """A plan's card on /moja-clanarina, up to the next card or section."""
    start = page.rindex("<", 0, page.index(f'id="plan-{key}"'))
    ends = [page.find(m, page.index(">", start)) for m in ('id="plan-', 'class="mc-sec"', "</main>")]
    return page[start:min(i for i in ends if i > 0)]


def test_moja_clanarina_follows_how_each_plan_is_paid(stripe_on):
    """/moja-clanarina with Stripe configured (18.10.2026). A card
    subscriber's plan shows the tier he pays for, says it renews by itself,
    and offers the other tiers and the portal; a cancelled one says until
    when it holds; a cash plan offers the move to the card; a plan not held,
    sold by card, offers the subscription; the ledger shows amounts and the
    portal's invoices."""
    ivan = make_user("ivan@test.local")
    db.set_stripe_customer(ivan, "cus_7")
    stripe_on["subs"]["sub_1"] = {"id": "sub_1", "metadata": {"qmt_user_id": str(ivan), "qmt_plan": "grupni"}}
    post_event(invoice_paid("in_1", "sub_1", cents=7000))          # grupni by card, 12 treninga
    db.record_payment(ivan, "online")                              # online in the gym
    m = {x.plan: x for x in db.memberships_for(ivan)}
    c = client_for("ivan@test.local")

    page = c.get("/moja-clanarina").text
    g = _card(page, "grupni")
    assert '<span class="chip ok"><span class="t">aktivna</span></span>' in g
    assert "Cijena 60–80 € / paket" in _text(g) and "70 €" not in g   # the owner's price, not Stripe's tier
    assert "Paket 12 treninga mjesečno" in _text(g)                # his tier: a fact of its own
    assert f"Pretplata se obnavlja automatski {m['grupni'].next_payment:%-d.%-m.%Y.} karticom." in _text(g)
    assert 'href="/raspored"><span><span class="t">Rezerviraj termin</span> →</span></a>' in g
    assert '<button type="submit" class="act"><span class="t">Kartica, računi, otkazivanje</span></button>' in g
    assert "Promijeni paket" in g and g.count('action="/placanje/grupni/promjena"') == 2
    assert ">8 treninga · 60 €</button>" in g and ">16 treninga · 80 €</button>" in g
    assert 'data-confirm="Novi paket vrijedi odmah — 80 € mjesečno.' in g

    o = _card(page, "online")                                      # cash, sellable: onto the card
    assert "Sljedeću uplatu obavi do" in _text(o)
    assert 'action="/placanje/online"' in o and '><span class="t">Prebaci na karticu</span></button>' in o
    assert "Kartica, računi, otkazivanje" not in o and "promjena" not in o

    # the plans he does not hold are Cjenik's (the night of 30.11.2026):
    # none sold by card there but those with a Stripe Price and no window
    prices = c.get("/cjenik").text
    assert "Pretplati se karticom" not in prices and "Pretplati se karticom" not in page
    assert prices.count("Za upis se javi treneru u dvorani.") == 2    # poluindividualni, prehrana
    assert prices.count("Plaća se na račun; trener ga aktivira kad uplata stigne.") == 4
    assert "Podaci za uplatu" not in _card(prices, "grupni")         # his is renewed by card

    bills = page[page.index('aria-labelledby="mcBills"'):]
    assert "Računi i kartica u Stripe portalu" in bills            # the portal's invoices
    assert '<th class="r"><span class="t">Iznos</span></th>' in bills and "70,00 €" in bills
    assert "—" in bills                                            # the uplata recorded in the gym, no amount

    # cancelled in the portal: it says so, and until when
    post_event({"type": "customer.subscription.updated",
                "data": {"object": {"id": "sub_1", "cancel_at_period_end": True}}})
    g = _card(c.get("/moja-clanarina").text, "grupni")
    assert '<span class="chip off"><span class="t">otkazana · vrijedi do kraja</span></span>' in g
    assert f"Pretplata je otkazana i vrijedi do {m['grupni'].dospijece:%-d.%-m.%Y.}" in _text(g)


def test_moja_clanarina_offers_the_card_for_a_cash_plan_a_lapsed_one_and_one_not_held(stripe_on):
    ana = make_user("ana@test.local")
    db.record_payment(ana, "grupni")                               # cash, running
    db.record_payment(ana, "online")
    with db.session_scope() as s:                                  # online lapsed a month ago
        mm = s.query(Membership).filter_by(plan="online").one()
        mm.next_payment = mm.next_payment - timedelta(days=70)
    page = client_for("ana@test.local").get("/moja-clanarina").text
    gr = _card(page, "grupni")                                     # cash, sold by card in tiers: onto the card
    assert 'action="/placanje/grupni"' in gr and '><span class="t">Prebaci na karticu</span></button>' in gr
    assert 'name="sessions" value="12" checked' in gr             # the tier picker, the middle tier preselected
    o = _card(page, "online")
    assert '<span class="chip lapsed"><span class="t">istekla</span></span>' in o
    assert '><span class="t">Pretplati se karticom</span></button>' in o and "Prebaci na karticu" not in o
    assert '<span class="hint"><span class="t">Mjesečno, otkazivo bilo kad.</span></span>' in o and "gotovin" not in page
    assert page.count('class="t">Pretplati se karticom</span>') == 1   # the lapsed one alone
    assert "Stripe portalu" not in page                            # no subscription: no portal


def test_the_owners_prices_print_everywhere_even_with_stripe_prices(stripe_on, monkeypatch):
    """Every price the site shows is the owner's text, the price.<plan>.*
    slots the gym owner retypes in place, even for a plan with a Stripe
    Price (18.10.2026, the owner's call, reversing that morning's "a Stripe
    Price wins": "for now the absolute truth is what my friend adds";
    Stripe's Prices are to be aligned to the slots later, in one place).
    Stripe has online at 55 € and grupni's tiers at 60 / 70 / 80 €: the
    landing never asks it, QMove START says the slot's 50 €, editable, the
    Dvorana card its 60–80 €, and no 55 € or "od 60 €" is anywhere on it.
    On /moja-clanarina a card subscriber's grupni says the slot too, his
    tier its Paket fact; Stripe's amounts are only inside the forms that
    charge them, his tier switch here (the checkout picker: Dodaj plan)."""
    asked = []                                                     # every look at Stripe's prices
    price_table = payments.price_table
    monkeypatch.setattr(payments, "price_table", lambda: asked.append(1) or price_table())
    make_user("trener@test.local")                                 # the owner, who edits the texts
    for example in copy.GYM_CARD_EXAMPLES:                         # the gym's two cards (rows since 20.10.2026)
        db.add_gym_card(None, example)
    t = client_for("trener@test.local")
    for c in (t, TestClient(app)):                                 # the editor's landing, a visitor's
        page = c.get("/").text
        offer, gym = page.split('id="usluge"')[1].split('id="dvorana"')
        start = offer.split('class="card offer')[1]
        dvorana, individualno = gym.split('class="card offer')[1:3]
        assert "50 € / mjesečno" in _text(start) and "60–80 € / paket" in _text(dvorana)
        assert "35 € / trening" in _text(individualno)
        assert "55 €" not in page and "od 60" not in page          # no Stripe number, no floor of its tiers
    assert asked == []                                             # the public page asks Stripe nothing
    start = page.split('id="usluge"')[1].split('class="card offer')[1]
    assert '<b><span class="t">50</span> €</b>' in start           # a visitor's: the slot's text
    page = t.get("/").text                                         # the editor's: every price a slot he opens
    assert 'data-copy="price.online.amount"' in page.split('id="usluge"')[1].split('class="card offer')[1]
    for plan in ("grupni", "individualni", "poluindividualni", "rehabilitacija"):
        assert f'data-copy="price.{plan}.amount"' in page.split('id="dvorana"')[1], plan

    ivan = make_user("ivan@test.local")
    stripe_on["subs"]["sub_1"] = {"id": "sub_1", "metadata": {"qmt_user_id": str(ivan), "qmt_plan": "grupni"}}
    post_event(invoice_paid("in_1", "sub_1", cents=7000))          # grupni by card, 12 treninga at 70 €
    page = client_for("ivan@test.local").get("/moja-clanarina").text
    g = _card(page, "grupni")
    cijena = g[g.index('<dt><span class="t">Cijena</span></dt>'):g.index('<dt><span class="t">Uplaćeno</span></dt>')]
    assert '<span class="t">60–80</span> € <small><span class="t">/ paket</span></small>' in cijena
    assert "Paket 12 treninga mjesečno" in _text(g) and "70 €" not in g
    assert ">8 treninga · 60 €</button>" in g and ">16 treninga · 80 €</button>" in g   # the switch: Stripe's
    assert asked                                                   # (read for those forms only)
    prices = client_for("ivan@test.local").get("/cjenik").text
    online = _card(prices, "online")                               # not held, sold by card: its confirmation first
    assert "50 € / mjesečno" in _text(online) and 'href="/pretplata/start" data-window="period"' in online
    assert not any(x in page + prices for x in ("55 €", "55,00 €"))


def test_disabled_stripe_touches_nothing(monkeypatch):
    monkeypatch.setattr(config, "STRIPE_SECRET_KEY", "")
    assert not payments.enabled()
    assert payments.sellable_plans() == set() and payments.price_table() == {}


# ---------- tier changes ----------

def test_tier_change_goes_through_stripe_and_updates_the_quota(stripe_on):
    ivan = make_user("ivan@test.local")
    stripe_on["subs"]["sub_1"] = {"id": "sub_1", "items": {"data": [{"id": "si_1", "price": {"id": "price_g12"}}]},
                                  "metadata": {"qmt_user_id": str(ivan), "qmt_plan": "grupni", "qmt_sessions": "12"}}
    post_event(invoice_paid("in_1", "sub_1", cents=7000))
    assert db.memberships_for(ivan)[0].sessions_per_cycle == 12
    c = client_for("ivan@test.local")

    page = c.get("/moja-clanarina").text
    assert "Paket 12 treninga mjesečno" in _text(page)          # his tier: the Paket fact
    assert "Cijena 60–80 € / paket" in _text(page) and "70 €" not in page   # the price: the owner's text
    assert 'action="/placanje/grupni/promjena"' in page
    assert "16 treninga · 80 €" in page and "8 treninga · 60 €" in page

    r = c.post("/placanje/grupni/promjena", data={"sessions": "16"}, follow_redirects=False)
    assert r.headers["location"].startswith("/moja-clanarina?ok=") and r.headers["location"].endswith("#plan-grupni")
    sid, kw = stripe_on["calls"]["modify"][0]
    assert sid == "sub_1"
    assert kw["items"] == [{"id": "si_1", "price": "price_g16"}]
    assert kw["proration_behavior"] == "create_prorations"
    assert kw["metadata"]["qmt_sessions"] == "16"
    assert db.memberships_for(ivan)[0].sessions_per_cycle == 16     # immediately

    # same tier again, or a tier that isn't priced: refused before Stripe
    assert "error" in c.post("/placanje/grupni/promjena", data={"sessions": "16"}, follow_redirects=False).headers["location"]
    assert "error" in c.post("/placanje/grupni/promjena", data={"sessions": "99"}, follow_redirects=False).headers["location"]
    assert len(stripe_on["calls"]["modify"]) == 1


def test_portal_tier_switch_arrives_by_webhook_and_price_wins_over_stale_metadata(stripe_on):
    ivan = make_user("ivan@test.local")
    stripe_on["subs"]["sub_1"] = {"id": "sub_1", "metadata": {"qmt_user_id": str(ivan), "qmt_plan": "grupni", "qmt_sessions": "12"}}
    post_event(invoice_paid("in_1", "sub_1", cents=7000))

    # the client switched to 8 in Stripe's portal: metadata still says 12, the price says 8
    r = post_event({"type": "customer.subscription.updated",
                    "data": {"object": {"id": "sub_1", "cancel_at_period_end": False,
                                        "metadata": {"qmt_user_id": str(ivan), "qmt_plan": "grupni", "qmt_sessions": "12"},
                                        "items": {"data": [{"price": {"id": "price_g8"}}]}}}})
    assert r.text == "updated"
    assert db.memberships_for(ivan)[0].sessions_per_cycle == 8

    # and next month's invoice on the new price restates 8, not the stale 12
    ev = invoice_paid("in_2", "sub_1", cents=6000)
    ev["data"]["object"]["lines"]["data"][0]["price"]["id"] = "price_g8"
    post_event(ev)
    assert db.memberships_for(ivan)[0].sessions_per_cycle == 8
