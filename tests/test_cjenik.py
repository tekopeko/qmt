"""The price list (/cjenik): a card a service, with what the gym owner's
list of 1.12.2026 (a PDF) says, and the services of it staff add themselves
(models.PriceItem).

The owner: "The PDF is a cjenik which Amir prepared just for you to take the
info out of it and adjust the cjenik we implemented. The rehabilitacija will
then be renamed to kineziterapija." and "lets remove the payment buttons
from the cjenik tab completely". His answers that day: kineziterapija's
bazna cijena is 50 € on 10.9.2026, the new services' are their prices that
day; QMove's are dated 1.12.2026, when they were released. That evening, of
the list as the PDF draws it: "can we go back to the previous layout … I
only wanted you to take the new info from Amir's pdf, not use his design";
the online trainings first, the group in one card with its three prices, no
switch in the gym's group, nothing of MojiMakrosi, and "in the bazna cjena,
I never want to have things like "od 30€"". Here: the groups and what each
card says, that nothing on it pays or books, whose plan says it is his, the
one number of a plan on every page, the words before a bazna cijena and
that it never says "od", the rename, the services (who may change them, the
first price, the cap under concurrency), the menu, and the migrations.
"""
from __future__ import annotations

import importlib.util
import os
import pathlib
import re
import threading
from datetime import date

os.environ["DATABASE_URL"] = "postgresql+psycopg:///qmt_test"
os.environ["ALLOWED_EMAILS"] = "ivan@test.local,sara@test.local"
os.environ["OWNER_EMAIL"] = "trener@test.local"

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi.testclient import TestClient
from sqlalchemy import inspect as sa_inspect, text as sa_text
from sqlalchemy.exc import IntegrityError

from qmt import auth, config, copy, db, payments
from qmt.models import PAKETI, PLAN_ABBR, PLAN_LABELS, PRICE_SECTIONS, Base, Membership, PriceItem, User
from qmt.web import app as web
from qmt.web.app import app

LAW = "Bazna cijena na 10.9.2026."


@pytest.fixture(autouse=True)
def clean_db():
    Base.metadata.drop_all(db.engine)
    Base.metadata.create_all(db.engine)
    yield


def make_user(email: str, is_trainer: bool = False, plans: tuple[str, ...] = ()) -> int:
    with db.session_scope() as s:
        u = User(email=email, name="Ime", last_name="Prezime", birth_date=date(1990, 1, 1),
                 password_hash=auth.hash_password("lozinka123"), email_verified=True, is_trainer=is_trainer,
                 is_admin=is_trainer)                 # the trainer here is Amir, an admin since 15.12.2026 (tests/test_uloge.py)
        s.add(u)
        s.flush()
        uid = u.id
    for plan in plans:
        db.record_payment(uid, plan)
    return uid


def client_for(email: str) -> TestClient:
    c = TestClient(app)
    r = c.post("/login", data={"email": email, "password": "lozinka123"}, follow_redirects=False)
    assert r.status_code == 303 and "error" not in r.headers["location"]
    return c


def his_services() -> None:
    """The services of the gym owner's list, as production's migrations have them."""
    for section, name, note, price, unit in copy.PRICE_ITEM_EXAMPLES:
        db.add_price_item(section, None, {"name": name, "note": note, "price": price, "unit": unit, "base_price": price,
                                          "base_label": LAW})


def main_of(c: TestClient) -> str:
    """The page's own part, without its style and its comments."""
    r = c.get("/cjenik")
    assert r.status_code == 200 and "<title>Cjenik — QMT</title>" in r.text
    page = r.text
    return page[page.index('<div class="cj">'):page.index("</main>")]


def read(html: str) -> str:
    """What a reader sees: tags dropped, whitespace collapsed, a price and
    its sign, and a label and its colon, together."""
    t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()
    return t.replace(" :", ":").replace(" .", ".")


def groups(c: TestClient) -> dict[str, dict[str, str]]:
    """Each group's heading -> its cards, name -> what the card says after
    it, in the page's order."""
    out = {}
    for part in main_of(c).split('<section class="cj-group')[1:]:
        part = part[:part.index("</section>")]
        head = read(part[part.index("<h2"):part.index("</h2>")])
        cards = [card[card.index("<h3"):].split("</h3>", 1) for card in part.split('<div class="card plan')[1:]]
        out[head] = {read(name): read(rest) for name, rest in cards}
    return out


def card_of(c: TestClient, plan: str) -> str:
    """A plan's card, its markup."""
    page = main_of(c)
    part = page[page.rindex('<div class="card plan', 0, page.index(f'id="plan-{plan}"')):]
    return part[:part.find('<div class="card plan', 1)].split("</section>")[0]


# ---------- what it says ----------

def test_the_page_is_three_groups_of_cards_with_the_gym_owners_prices():
    """Online first, as on the front page, then the gym's plans and his
    other services, then education: each card its name, its price with what
    it is for, the bazna cijena and its text. The group is one card with its
    three prices, each with its own. Only QMove's group has a switch, and
    it opens on the yearly prices, as the front page's does."""
    his_services()
    seen = groups(TestClient(app))
    assert list(seen) == ["Online treninzi", "Usluge u dvorani", "Edukacija i e-knjige"]
    gym, paid = seen["Usluge u dvorani"], "Plaća se na račun; trener ga aktivira kad uplata stigne."
    assert list(seen["Online treninzi"]) == ["QMove START", "QMove PRO", "QMove ELITE"]
    assert gym == {
        "Grupni trening":
            f"60 € 8 treninga mjesečno 7,50 € po treningu {LAW}: 60 € "
            f"70 € 12 treninga mjesečno · 3x tjedno 5,83 € po treningu {LAW}: 70 € "
            f"80 € 16 treninga mjesečno · 4x tjedno 5,00 € po treningu {LAW}: 80 € "
            f"Satni termini u malim grupama do 8 polaznika — rezerviraš u rasporedu. {paid}",
        "Individualni trening": f"35 € / trening {LAW}: 35 € Rad 1:1 s trenerom, termini po dogovoru. {paid}",
        "Poluindividualni trening": f"25 € / trening {LAW}: 25 € Trening u dvoje ili troje — pola puta između "
                                    "grupe i 1:1. Za upis se javi treneru u dvorani.",
        "Trening na reformeru": f"40 € / trening {LAW}: 40 € Trening na reformeru 1:1 s trenerom, po tvojoj mjeri. {paid}",
        "Kineziterapija": f"50 € / terapija {LAW}: 50 € Programi povratka nakon ozljede, 1:1 stručno vođeni. {paid}",
        "Tecar tretman": f"30 € / tretman {LAW}: 30 €",
        "Limfna drenaža": f"15 € / tretman {LAW}: 15 €",
        "Paket 10 tretmana leđa": f"500 € {LAW}: 500 € Paket za problem s leđima",
        "Analiza posture i procjena stanja": f"60 € {LAW}: 60 € Polazna procjena prije programa",
    }
    assert list(gym)[:5] == ["Grupni trening", "Individualni trening", "Poluindividualni trening",
                             "Trening na reformeru", "Kineziterapija"]
    assert list(gym)[5:] == [name for section, name, *_ in copy.PRICE_ITEM_EXAMPLES if section == "dvorana"]
    assert seen["Edukacija i e-knjige"] == {
        "ABC of Fitness": f"150 € {LAW}: 150 € Osnove treninga", "ABC of Nutrition": f"200 € {LAW}: 200 € Osnove prehrane",
        "ABC of Spine": f"200 € {LAW}: 200 € Zdravlje leđa", "E-book: Bolna leđa": f"29 € {LAW}: 29 € Digitalno izdanje"}
    page = main_of(TestClient(app))
    online, rest = page.split('id="cj-dvorana"')
    assert online.count('class="period"') == 1 and 'aria-selected="true" data-period="year"' in online
    assert online.count('data-period="month" hidden') == 3 and "data-period" not in rest
    assert page.count("Najpopularnije") == 1 and "Najpopularnije" in card_of(TestClient(app), "grupni")
    # four services or two stand two to a row; the five plans fill their own grid
    assert page.count('<div class="plan-grid">') == 2 and page.count('<div class="plan-grid pairs">') == 2
    notes = page[page.index('<div class="cj-notes">'):]
    assert read(notes) == "QMove cijene prikazane su po mjesecu, uz mjesečnu ili godišnju naplatu."
    assert "<h" not in notes and "označene s" not in page and "radna verzija" not in page   # nor the note on "od" (the owner)
    # the plan gate's alert and older links lead to a plan's card
    for key in ("grupni", "individualni", "poluindividualni", "reformer", "rehabilitacija",
                "online", "online-pro", "online-elite"):
        assert page.count(f'id="plan-{key}"') == 1, key


def test_nothing_of_mojimakrosi_is_on_it_and_its_amounts_stay():
    """The owner: "remove all things concerning mojimakrosi from the cjenik
    until we connect and implement mojimakrosi completely". Its amounts are
    still the plan's on /moja-clanarina."""
    his_services()
    make_user("trener@test.local", is_trainer=True)
    uid = make_user("ivan@test.local", plans=("prehrana",))
    assert uid
    for c in (TestClient(app), client_for("trener@test.local"), client_for("ivan@test.local")):
        page = main_of(c)
        assert "makros" not in page.lower() and "plan-prehrana" not in page and "addon." not in page
        assert "Prehrana" not in read(page)
    own = read(client_for("ivan@test.local").get("/moja-clanarina").text)
    assert "3 € uz dvoranu" in own and "5 € uz online" in own
    assert not [k for k in copy.SLOTS if k.startswith("cjenik.") and "makros" in str(copy.SLOTS[k].default).lower()]


def test_nothing_on_it_pays_or_books_whoever_is_looking(monkeypatch):
    """The gym owner's decision: no button that buys, no form and no
    window, for a visitor, a member with and without plans, and with Stripe
    on. The only two buttons are the halves of QMove's Mjesečno / Godišnje
    switch, which changes the prices shown. Two links, in one sentence: to
    the plans on the front page, QMove's section (the owner: not the gym's),
    and to the contact, both there. It never asks Stripe."""
    his_services()
    make_user("sara@test.local")
    ivan = make_user("ivan@test.local", plans=("grupni", "poluindividualni"))
    db.record_payment(ivan, "online", tier="pro")
    clients = (TestClient(app), client_for("sara@test.local"), client_for("ivan@test.local"))
    for stripe in (False, True):
        monkeypatch.setattr(payments, "enabled", lambda: stripe)
        monkeypatch.setattr(payments, "price_table", lambda: pytest.fail("Cjenik asked Stripe"))
        monkeypatch.setattr(payments, "sellable_plans", lambda: pytest.fail("Cjenik asked Stripe"))
        for c in clients:
            page = main_of(c)
            assert not re.search(r"<(form|input)\b", page) and "data-window" not in page
            assert re.findall(r"<button [^>]*>([^<]+)<", page) == ["Mjesečno", "Godišnje"]
            assert page.count("<button") == page.count('<button type="button" role="tab"') == 2
            assert "/uplata/" not in page and "/pretplata/" not in page and "/placanje/" not in page
            assert re.findall(r'<a [^>]*href="([^"]+)"', page) == ["/#usluge", "/#kontakt"]
            assert all(f'id="{at}"' in c.get("/").text for at in ("usluge", "kontakt"))
            assert "Plan biraš na početnoj stranici. Za ostale usluge javi se treneru." in read(page)
            assert 'id="winDlg"' not in c.get("/cjenik").text
            assert "data-copy" not in page                             # no editor markup


def test_a_members_running_plans_say_they_are_his():
    """The words at the card's foot and its green edge, whoever sold it: a
    QMove programme only when it is his. A plan that ran out says nothing,
    prehrana has no card, and a visitor has none."""
    his_services()
    uid = make_user("ivan@test.local", plans=("grupni", "individualni", "poluindividualni", "prehrana"))
    db.record_payment(uid, "online", tier="pro")
    db.record_payment(uid, "reformer", slots=3)
    with db.session_scope() as s:
        m = s.query(Membership).filter_by(user_id=uid, plan="poluindividualni").one()
        m.next_payment = date(2025, 1, 1)
    mine = "✓ Tvoj plan"
    assert mine not in main_of(TestClient(app))
    c = client_for("ivan@test.local")
    assert main_of(c).count(mine) == 4
    for key in ("grupni", "individualni", "reformer", "online-pro"):
        card = card_of(c, key)
        assert read(card).endswith(mine) and re.match(r'<div class="card plan[a-z ]* mine"', card), key
    for key in ("poluindividualni", "rehabilitacija", "online", "online-elite"):
        assert mine not in card_of(c, key) and " mine" not in card_of(c, key).split(">")[0], key


def test_a_plans_number_is_one_text_on_every_page_and_his_services_are_his_alone():
    """A plan's price on its card is the price the rest of the app prints,
    so retyping it changes both; its first bazna cijena stays his to
    retype. The pakets' are Cjenik's own."""
    uid = make_user("ivan@test.local")
    db.record_payment(uid, "reformer", slots=2)
    make_user("trener@test.local", is_trainer=True)
    t, ivan = client_for("trener@test.local"), client_for("ivan@test.local")
    assert t.post("/copy/price.reformer.amount", data={"text": "45"}).json()["ok"]
    assert f"45 € / trening {LAW}: 40 €" in read(card_of(ivan, "reformer"))
    assert '<span class="t">45</span> €' in ivan.get("/moja-clanarina").text
    assert t.post("/copy/plan.reformer.name", data={"text": "Reformer pilates"}).json()["ok"]
    assert "Reformer pilates" in card_of(ivan, "reformer") and "Reformer pilates" in ivan.get("/moja-clanarina").text
    assert t.post("/copy/cjenik.grupni8.price", data={"text": "65"}).json()["ok"]
    assert f"65 € 8 treninga mjesečno 7,50 € po treningu {LAW}: 60 €" in read(card_of(ivan, "grupni"))
    # a text emptied leaves no empty line for a member, nor a chip; a price comes back
    assert t.post("/copy/cjenik.reformer.text", data={"text": " "}).json()["text"] == ""
    assert "plan-desc" not in card_of(ivan, "reformer")
    t.post("/copy/cjenik.featured", data={"text": ""})
    t.post("/copy/cjenik.grupni8.per", data={"text": ""})
    assert "featured-tag" not in card_of(ivan, "grupni") and card_of(ivan, "grupni").count('class="per"') == 2
    assert t.post("/copy/cjenik.grupni8.price", data={"text": ""}).json()["text"] == "60"
    editor = main_of(t)
    for key in ("cjenik.title", "cjenik.lead", "cjenik.how", "cjenik.how_contact", "cjenik.featured",
                "cjenik.h.online", "cjenik.h.dvorana", "cjenik.h.edukacija",
                "cjenik.grupni16.per", "cjenik.grupni16.base", "cjenik.grupni.text", "plan.rehabilitacija.name",
                "price.rehabilitacija.amount", "price.rehabilitacija.unit", "price.rehabilitacija.base",
                "cjenik.rehabilitacija.text", "cjenik.online.elite.text",
                "price.base_label", "price.base_label_online", "offer.online2.title"):
        assert f'data-copy="{key}"' in editor, key


def test_qmoves_prices_name_their_release_and_every_other_the_laws_day():
    """The owner: "change the bazna cijena date on the qmove start, pro and
    elite to 1.12.2026. since that is the date when these are released":
    on Cjenik, the front page, the confirmation and a member's own plan;
    the gym's and the MojiMakrosi add-on's keep 10.9.2026."""
    for key in copy.BASE_OF:
        qmove = key in ("price.online.amount", "offer.online.year_price", "offer.online2.price",
                        "offer.online2.year_price", "offer.online3.price", "offer.online3.year_price")
        assert copy.base_label(key) == ("price.base_label_online" if qmove else "price.base_label"), key
    assert copy.SLOTS["price.base_label"].default == LAW
    release = copy.SLOTS["price.base_label_online"].default
    assert release == "Bazna cijena na 1.12.2026."
    uid = make_user("ivan@test.local")
    db.record_payment(uid, "online", tier="start")
    make_user("sara@test.local")
    for key, txt in (("offer.online.year_price", "15 €"), ("offer.online2.price", "od 30 €"), ("offer.online2.year_price", "20 €"),
                     ("offer.online3.price", "60 €"), ("offer.online3.year_price", "od 40 €")):
        db.set_copy(key, txt, None)
        db.set_copy(copy.BASE_OF[key], txt, None)
    qmove = groups(TestClient(app))["Online treninzi"]
    assert sum(card.count(release) for card in qmove.values()) == 6 and LAW not in str(qmove)
    pro, elite = (re.sub(r" +", " ", qmove[f"QMove {n}"]) for n in ("PRO", "ELITE"))
    assert f"od 30 € {release}: 30 €" in pro and f"20 € {release}: 20 €" in pro          # the price's "od" alone
    assert f"od 40 € {release}: 40 €" in elite
    home = TestClient(app).get("/").text
    usluge = home[home.index('id="usluge"'):home.index("</section>", home.index('id="usluge"'))]
    assert usluge.count(release) == 6 and LAW not in usluge
    sara = client_for("sara@test.local")
    assert release in sara.get("/pretplata/pro").text and LAW not in sara.get("/pretplata/pro").text
    own = client_for("ivan@test.local").get("/moja-clanarina").text
    assert release in own and LAW not in own


def test_a_bazna_cijena_never_says_od():
    """The owner: "I never want to have things like "od 30€"". Whatever is
    saved as one loses it, typed as a base or copied from a price's first
    number: a slot's, a gym card's and a service's. The prices keep theirs.
    Where Grupni's price is a range its base is the three pakets' own."""
    for said, kept in (("od 30 €", "30 €"), ("Od 18", "18"), ("od25", "25"), ("30 € ili od 20 €", "30 € ili 20 €"),
                       ("60 / 70 / 80", "60 / 70 / 80"), ("na upit", "na upit"), ("", ""), ("vodi 3", "vodi 3")):
        assert copy.as_base(said) == kept, said
    assert copy.BASE_KEYS == set(copy.BASE_OF.values())
    assert [k for k in copy.BASE_KEYS if copy.as_base(copy.SLOTS[k].default) != copy.SLOTS[k].default] == []
    assert (copy.SLOTS["price.prehrana.amount"].default, copy.SLOTS["price.prehrana.base"].default) == ("3", "3")

    make_user("trener@test.local", is_trainer=True)
    ivan = make_user("ivan@test.local", plans=("grupni",))
    t, member, guest = client_for("trener@test.local"), client_for("ivan@test.local"), TestClient(app)
    card = db.add_gym_card(None, {**copy.GYM_CARD_BLANK, "base_price": "od 12 €"})
    assert ivan and card.base_price == "12 €"
    # typed as a base
    r = t.post("/copy/price.poluindividualni.base", data={"text": "od 18"}).json()
    assert r == {"ok": True, "text": "18", "default": False} and db.copy_texts()["price.poluindividualni.base"] == "18"
    assert t.post(f"/copy/dvorana.{card.id}.base_price", data={"text": "Od 15 €"}).json()["text"] == "15 €"
    # a price's first number
    r = t.post("/copy/offer.online2.price", data={"text": "od 30 €"}).json()
    assert r["text"] == "od 30 €" and r["also"] == [{"key": "offer.online2.base", "text": "30 €"}]
    r = t.post(f"/copy/dvorana.{card.id}.year_price", data={"text": "od 400 €"}).json()
    assert r["text"] == "od 400 €" and r["also"] == [{"key": f"dvorana.{card.id}.base_year_price", "text": "400 €"}]
    item = db.add_price_item("dvorana", None, {"base_price": "od 9"})
    assert item.base_price == "9"
    t.post(f"/copy/cjenik.{item.id}.base_price", data={"text": ""})
    r = t.post(f"/copy/cjenik.{item.id}.price", data={"text": "od 45"}).json()
    assert r["text"] == "od 45" and r["also"] == [{"key": f"cjenik.{item.id}.base_price", "text": "45"}]
    for page in (guest.get("/").text, guest.get("/cjenik").text, member.get("/moja-clanarina").text):
        bases = re.findall(r'<small class="base">(.*?)</small>', page, flags=re.S)
        assert bases and not [b for b in bases if re.search(r"\bod\s", read(b), re.I)]
    # the range, and its three bases
    db.add_gym_card(None, copy.GYM_CARD_EXAMPLES[0])
    for page in (guest.get("/").text, member.get("/moja-clanarina").text):
        assert f"60–80 € / paket {LAW}: 60 / 70 / 80 €" in re.sub(r" +", " ", read(page))


def test_no_price_the_app_starts_with_says_od():
    """The owner, of the prices that still did: "please remove it from the
    app completely if there are more occurences of it". No default text,
    example card, announcement or service puts "od" before an amount, nor
    does a template. What staff type is theirs, and kept as typed."""
    said = re.compile(r"\bod\s*\d[\d.,]*\s*€|\bod\s*€|već od", re.I)
    texts = []
    for key, slot in copy.SLOTS.items():
        default = getattr(slot, "default", None)
        parts = (default,) if isinstance(default, str) else default if isinstance(default, tuple) else ()
        texts += [(key, part) for entry in parts for part in ((entry,) if isinstance(entry, str) else entry)]
    for example in (*copy.GYM_CARD_EXAMPLES, copy.GYM_CARD_BLANK, *copy.ANNOUNCEMENT_EXAMPLES, copy.PRICE_ITEM_BLANK):
        texts += [("row", v) for value in example.values() for v in ((value,) if isinstance(value, str) else value)]
    texts += [("service", part) for row in copy.PRICE_ITEM_EXAMPLES for part in row]
    assert len(texts) > 500 and [x for x in texts if said.search(x[1])] == []
    for key in (*copy.BASE_OF, *copy.BASE_KEYS):                  # an amount with no sign of its own too ("od 3")
        assert not re.search(r"\bod\b", copy.SLOTS[key].default, re.I), key
    for path in (pathlib.Path(web.__file__).parent / "templates").glob("*.html"):
        shown = re.sub(r"\{#.*?#\}|/\*.*?\*/|<!--.*?-->", "", path.read_text(encoding="utf-8"), flags=re.S)
        assert not said.search(shown), path.name
    assert not said.search("Razina 2 od 3, više od 15 godina, od 16 do 20 h") and said.search("i to od 18 € po treningu")


def test_rehabilitacija_reads_kineziterapija_and_keeps_its_key():
    """The owner: "The rehabilitacija will then be renamed to
    kineziterapija". Its key, its address and its number on people's
    statements stay. The questionnaire's answer of that name is untouched
    ("Dont change the questioanire yet"), and so is the guide's text, the
    gym owner's own."""
    from qmt import uplatnica

    assert PLAN_LABELS["rehabilitacija"] == "Kineziterapija" and PLAN_ABBR["rehabilitacija"] == "KT"
    assert len(set(PLAN_ABBR.values())) == len(PLAN_ABBR)
    assert uplatnica.PLAN_NO["rehabilitacija"] == 4
    said = {key: slot.default for key, slot in copy.SLOTS.items()
            if isinstance(getattr(slot, "default", None), str) and "rehabilitacij" in slot.default.lower()}
    assert set(said) <= {"vodic.2.text"}, said
    labels = [slot.label for slot in copy.SLOTS.values() if "rehabilitacij" in getattr(slot, "label", "").lower()]
    assert labels == []
    folder = pathlib.Path(web.__file__).parent / "templates"
    for path in folder.glob("*.html"):
        shown = re.sub(r"\{#.*?#\}|\{%.*?%\}|\{\{.*?\}\}", "", path.read_text(encoding="utf-8"), flags=re.S)
        assert "ehabilitacij" not in shown, path.name


def test_it_is_the_members_alone_while_prices_are_hidden_from_guests(monkeypatch):
    """PUBLIC_PRICES=off hides every price from guests: the price list too,
    its link with it; a member keeps both."""
    make_user("sara@test.local")
    assert '<a href="/cjenik" class="dark">Cjenik</a>' in TestClient(app).get("/cjenik").text
    monkeypatch.setattr(config, "prices_public", lambda: False)
    monkeypatch.setitem(web.templates.env.globals, "prices_public", lambda: False)
    guest = TestClient(app)
    r = guest.get("/cjenik", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login?next=/cjenik"
    assert 'href="/cjenik"' not in guest.get("/").text
    page = client_for("sara@test.local").get("/cjenik").text
    assert "7,50 € po treningu" in page and '<a href="/cjenik" class="on">Cjenik</a>' in page


def test_staff_have_it_in_the_sadrzaj_menu_and_keep_the_view_they_are_in():
    """The owner: "How can I even open the cjenik as an admin?" and "the
    cjenik should also go to the sadrzaj menu": Tekstovi, Cjenik, Upitnik,
    Vodič. It is a shared page, so opening it leaves the admin view as it
    is, its menu lit, and the member view too, its tab lit."""
    make_user("trener@test.local", is_trainer=True)
    t = client_for("trener@test.local")
    page = t.get("/cjenik").text
    menu = page[page.index('id="sadrzajMenu"'):]
    menu = menu[:menu.index("</div>")]
    assert re.findall(r'href="([^"]+)"', menu) == ["/tekstovi", "/cjenik", "/upitnik", "/vodic"]
    assert re.findall(r"<span>([^<]+)</span>", menu) == ["Tekstovi", "Cjenik", "Upitnik", "Vodič"]
    assert re.search(r'href="/cjenik" role="menuitem" aria-current="page"', menu)
    assert 'id="sadrzajBtn" class="navbtn menu-btn on"' in page
    assert 'href="/cjenik" role="menuitem">' in t.get("/tekstovi").text      # not current elsewhere
    t.post("/pogled", data={"view": "member"})
    page = t.get("/cjenik").text
    assert 'id="sadrzajMenu"' not in page and '<a href="/cjenik" class="on">Cjenik</a>' in page
    assert 'id="sadrzajMenu"' not in t.get("/").text                         # still the member view


# ---------- the services staff add ----------

def test_only_staff_add_retype_and_delete_the_services():
    """The routes and the virtual keys are staff's; a section that is none
    and a field a service does not have are refused."""
    his_services()
    make_user("sara@test.local")
    make_user("studio@test.local", is_trainer=True)
    make_user("trener@test.local")                                 # the owner, no trainer's flag
    first = db.price_items()["dvorana"][0].id
    for c, refused, unsaved in ((TestClient(app), 303, 401), (client_for("sara@test.local"), 403, 403)):
        for path, data in (("/cjenik/stavka/nova", {"section": "edukacija"}), (f"/cjenik/stavka/{first}/obrisi", {})):
            assert c.post(path, data=data, follow_redirects=False).status_code == refused, path
        assert c.post(f"/copy/cjenik.{first}.price", data={"text": "1"}).status_code == unsaved
    assert sum(map(len, db.price_items().values())) == 8 and db.price_item(first).price == "30"

    t = client_for("studio@test.local")
    for c in (t, client_for("trener@test.local")):
        r = c.post("/cjenik/stavka/nova", data={"section": "edukacija"}, follow_redirects=False)
        assert r.headers["location"] == "/cjenik#cj-edukacija"
    assert [i.name for i in db.price_items()["edukacija"]][-2:] == ["Nova usluga", "Nova usluga"]
    for bad in ("", "grupni", "abc", "x"):
        r = t.post("/cjenik/stavka/nova", data={"section": bad}, follow_redirects=False)
        assert "error=" in r.headers["location"], bad
    for key in (f"cjenik.{first}.section", f"cjenik.{first}.position", f"cjenik.{first}.id", "cjenik.999999.name",
                f"cjenik.0{first}.name"):
        assert t.post(f"/copy/{key}", data={"text": "x"}).status_code == 404, key
    r = t.post(f"/copy/cjenik.{first}.name", data={"text": "x" * (copy.CAP + 1)})
    assert r.status_code == 400 and db.price_item(first).name == "Tecar tretman"

    r = t.post(f"/cjenik/stavka/{first}/obrisi", follow_redirects=False)
    assert r.headers["location"] == "/cjenik#cj-dvorana" and db.price_item(first) is None
    assert t.post(f"/cjenik/stavka/{first}/obrisi", follow_redirects=False).headers["location"] == "/cjenik"
    assert t.post(f"/copy/cjenik.{first}.name", data={"text": "x"}).status_code == 404


def test_a_new_services_first_price_is_its_bazna_cijena_on_the_day_it_is_added(monkeypatch):
    """The law's base of a service first offered after 10.9.2026 is its
    price that day: the first number typed is the base, dated the day the
    service was added, and a later price leaves it alone. While there is no
    number, no bazna cijena prints."""
    monkeypatch.setattr(config, "today", lambda: date(2027, 1, 15))
    make_user("trener@test.local", is_trainer=True)
    t, guest = client_for("trener@test.local"), TestClient(app)
    t.post("/cjenik/stavka/nova", data={"section": "edukacija"})
    item = db.price_items()["edukacija"][0]
    assert (item.price, item.unit, item.base_price, item.base_label) == ("na upit", "", "", "Bazna cijena na 15.1.2027.")
    key = f"cjenik.{item.id}"
    assert groups(guest)["Edukacija i e-knjige"] == {"Nova usluga": "na upit Kratki opis — klikni i upiši."}

    assert t.post(f"/copy/{key}.name", data={"text": "Masaža"}).json() == {"ok": True, "text": "Masaža", "default": False}
    r = t.post(f"/copy/{key}.price", data={"text": "45"}).json()
    assert r == {"ok": True, "text": "45", "default": False, "also": [{"key": f"{key}.base_price", "text": "45"}]}
    said = "{} Bazna cijena na 15.1.2027.: 45 € Kratki opis — klikni i upiši."
    assert groups(guest)["Edukacija i e-knjige"] == {"Masaža": said.format("45 €")}
    assert "also" not in t.post(f"/copy/{key}.price", data={"text": "od 50 €"}).json()
    assert t.post(f"/copy/{key}.unit", data={"text": "/ sat"}).json()["text"] == "/ sat"
    assert groups(guest)["Edukacija i e-knjige"] == {"Masaža": said.format("od 50 € / sat")}
    # an emptied note leaves no line; Zadano puts a placeholder back
    t.post(f"/copy/{key}.note", data={"text": ""})
    assert "plan-desc" not in main_of(guest).split('id="cj-edukacija"', 1)[1].split("</section>")[0]
    assert t.post(f"/copy/{key}.price", data={"text": "", "reset": "1"}).json()["text"] == "na upit"


def test_a_group_with_no_card_is_the_editors_alone():
    """A reader gets no heading over nothing; the editor's is hidden until
    edit mode, where he can add to it. The plans' group always shows, and
    what he adds there is a grid of its own after theirs."""
    make_user("trener@test.local", is_trainer=True)
    assert list(groups(TestClient(app))) == ["Online treninzi", "Usluge u dvorani"]
    t = client_for("trener@test.local")
    editor = main_of(t)
    assert editor.count('<section class="cj-group is-empty"') == 1
    assert re.findall(r'name="section" value="(\w+)"', editor) == list(PRICE_SECTIONS) == ["dvorana", "edukacija"]
    for n, pairs in ((1, False), (2, True), (3, False), (4, True), (5, False)):
        t.post("/cjenik/stavka/nova", data={"section": "dvorana"})
        gym = main_of(TestClient(app)).split('id="cj-dvorana"', 1)[1]
        assert re.findall(r'<div class="plan-grid( pairs)?">', gym) == ["", " pairs" if pairs else ""], n
        assert gym.count('<div class="card plan') == 5 + n


def test_the_services_never_pass_their_cap_however_many_are_added_at_once():
    """Four taps at once with room for one: one service more, and no two on
    one position (db.add_price_item counts under the table's lock). At the
    cap the page offers no more, and the route says why."""
    make_user("trener@test.local", is_trainer=True)
    for _ in range(db.MAX_PRICE_ITEMS - 1):
        assert db.add_price_item("edukacija", None) is not None
    gate, got = threading.Barrier(4), []

    def add():
        gate.wait()
        got.append(db.add_price_item("dvorana", None))

    threads = [threading.Thread(target=add) for _ in range(4)]
    [x.start() for x in threads]
    [x.join() for x in threads]
    assert sorted(x is None for x in got) == [False, True, True, True]
    with db.session_scope() as s:
        assert [i.position for i in s.query(PriceItem).order_by(PriceItem.position)] == list(range(1, db.MAX_PRICE_ITEMS + 1))
    t = client_for("trener@test.local")
    assert 'action="/cjenik/stavka/nova"' not in main_of(t)
    r = t.post("/cjenik/stavka/nova", data={"section": "edukacija"}, follow_redirects=False)
    assert "error=Najvi" in r.headers["location"] and r.headers["location"].endswith("#cj-edukacija")


def _migration(name: str):
    path = pathlib.Path(__file__).resolve().parent.parent / "alembic" / "versions" / name
    spec = importlib.util.spec_from_file_location(path.stem, path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    return migration


def test_the_migrations_bring_the_eight_services_the_reminders_day_and_the_cards():
    """d4b7e2c9a610 and c6e2a9b7f415 on tables as they were before them: the
    gym owner's eight services, in his order, each base its price on
    10.9.2026; then the units and the two groups, which together are the
    app's own examples. A note staff retyped stays. Every base saved with
    "od" loses it, in each of the three places, and no price does. A section
    that is none is refused, and no member has put the questionnaire off.
    The downgrades take it back."""
    first, cards = _migration("d4b7e2c9a610_price_items.py"), _migration("c6e2a9b7f415_price_cards.py")
    assert first.down_revision == "a9d4e1c7b356" and cards.down_revision == "a3f7c1e9d584"
    make_user("sara@test.local")
    card = db.add_gym_card(None, copy.GYM_CARD_EXAMPLES[0]).id
    with db.engine.connect() as conn:
        with conn.begin() as tx:
            def run(step):
                with Operations.context(MigrationContext.configure(conn)):
                    step()

            def rows(columns):
                return [tuple(r) for r in conn.execute(sa_text(f"SELECT {columns} FROM price_items ORDER BY position"))]

            run(cards.downgrade)
            run(first.downgrade)
            assert conn.execute(sa_text("SELECT to_regclass('price_items')")).scalar() is None
            assert "upitnik_remind_on" not in {c["name"] for c in sa_inspect(conn).get_columns("users")}
            run(first.upgrade)
            assert rows("section, name, note, price") == list(first.LINES) and len(first.LINES) == 8
            assert conn.execute(sa_text("SELECT count(*) FROM price_items WHERE base_price = price AND base_label = :l"),
                                {"l": LAW}).scalar() == 8
            assert conn.execute(sa_text("SELECT count(*) FROM users WHERE upitnik_remind_on IS NULL")).scalar() == 1

            conn.execute(sa_text("UPDATE price_items SET note = 'Po dogovoru', base_price = 'od 15' WHERE name = 'Limfna drenaža'"))
            conn.execute(sa_text("UPDATE gym_cards SET price = 'od 35 €', base_price = 'od 35 €', base_year_price = 'Od 300'"))
            conn.execute(sa_text(
                "INSERT INTO site_copy (key, text) VALUES ('price.online.amount', 'od 25'), ('price.online.base', 'od 25'), "
                "('offer.online3.year_base', 'od 40 €'), ('offer.online3.year_price', 'od 40 €'), "
                "('price.grupni.year_base', 'na upit'), ('price.base_label', 'Bazna cijena od 10.9.2026.')"))
            run(cards.upgrade)
            texts = dict(tuple(r) for r in conn.execute(sa_text("SELECT key, text FROM site_copy")))
            assert texts == {"price.online.amount": "od 25", "price.online.base": "25", "offer.online3.year_base": "40 €",
                             "offer.online3.year_price": "od 40 €", "price.grupni.year_base": "na upit",
                             "price.base_label": "Bazna cijena od 10.9.2026."}
            assert conn.execute(sa_text("SELECT price, base_price, base_year_price FROM gym_cards WHERE id = :i"),
                                {"i": card}).one() == ("od 35 €", "35 €", "300")
            want = [list(x) for x in copy.PRICE_ITEM_EXAMPLES]
            want[1][2], want[1][4] = "Po dogovoru", ""                  # his own words, no unit made of them
            assert rows("section, name, note, price, unit") == [tuple(x) for x in want]
            assert conn.execute(sa_text("SELECT base_price FROM price_items WHERE name = 'Limfna drenaža'")).scalar() == "15"
            with pytest.raises(IntegrityError, match="ck_price_items_section"), conn.begin_nested():
                conn.execute(sa_text("INSERT INTO price_items (section, position) VALUES ('abc', 99)"))
            run(cards.downgrade)
            assert rows("note")[:2] == [("Cijena po tretmanu",), ("Po dogovoru",)]
            assert {s for s, in rows("section")} == {"terapije", "abc"}
            run(cards.upgrade)
            assert rows("section, name, note, price, unit") == [tuple(x) for x in want]
            tx.rollback()
