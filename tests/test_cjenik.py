"""The price list (/cjenik) as the gym owner sent it on 1.12.2026 (a PDF,
"radna verzija"), and the lines of it staff add themselves (models.PriceItem).

The owner: "The PDF is a cjenik which Amir prepared just for you to take the
info out of it and adjust the cjenik we implemented. The rehabilitacija will
then be renamed to kineziterapija." and "lets remove the payment buttons
from the cjenik tab completely". His answers that day: kineziterapija's
bazna cijena is 50 € on 10.9.2026, the new services' are their prices that
day; QMove's are dated 1.12.2026, when they were released. Here: the
sections and what each says, that nothing on it pays or books, whose plan
says it is his, the one number of a plan on every page, the words before a
bazna cijena, the rename, and the lines (who may change them, the first
price, the cap under concurrency, the migration).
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
                 password_hash=auth.hash_password("lozinka123"), email_verified=True, is_trainer=is_trainer)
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


def his_lines() -> None:
    """The lines of the gym owner's list, as production's migration has them."""
    for section, name, note, price in copy.PRICE_ITEM_EXAMPLES:
        db.add_price_item(section, None, {"name": name, "note": note, "price": price, "base_price": price,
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


def sections(c: TestClient) -> dict[str, str]:
    """Each section's heading -> what the rest of it says."""
    out = {}
    for part in main_of(c).split('<section class="cj-sec')[1:]:
        head, rest = part[part.index("<h2"):].split("</h2>", 1)
        out[read(head)] = read(rest)
    return out


def line_of(c: TestClient, plan: str) -> str:
    part = main_of(c).split(f'id="plan-{plan}"', 1)[1]
    return part[:part.index("</li>")]


# ---------- what it says ----------

def test_the_page_is_the_gym_owners_list_in_his_order():
    """Every section and line of the PDF, each price with its bazna cijena
    beside it; "Ovo je radna verzija …", his note to us, is no text of a
    price list members read. Prehrana (the MojiMakrosi add-on), the app's
    own, is after them, before the notes. QMove says both its prices at
    once: nothing is behind a switch."""
    his_lines()
    seen = sections(TestClient(app))
    assert list(seen) == ["Grupni treninzi", "Individualni i mali grupni treninzi", "Kineziterapija i terapije",
                          "Procjena stanja", "ABC edukativni paketi", "E-knjige", "QMove · Online članarina",
                          "Prehrana", "Napomene"]
    assert seen["Grupni treninzi"] == (
        f"8 treninga mjesečno 60 € 7,50 € po treningu {LAW}: 60 € "
        f"12 treninga mjesečno · 3x tjedno 70 € 5,83 € po treningu {LAW}: 70 € "
        f"16 treninga mjesečno · 4x tjedno 80 € 5,00 € po treningu {LAW}: 80 €")
    assert seen["Individualni i mali grupni treninzi"] == (
        f"Individualni trening 35 € Jedan na jedan s trenerom {LAW}: 35 € "
        f"Poluindividualni trening 25 € Cijena po treningu {LAW}: 25 € "
        f"Trening na reformeru 40 € Cijena po treningu {LAW}: 40 €")
    assert seen["Kineziterapija i terapije"] == (
        f"Kineziterapija 50 € Cijena po terapiji {LAW}: 50 € Tecar tretman 30 € Cijena po tretmanu {LAW}: 30 € "
        f"Limfna drenaža 15 € Cijena po tretmanu {LAW}: 15 € "
        f"Paket 10 tretmana leđa 500 € Paket za problem s leđima {LAW}: 500 €")
    assert seen["Procjena stanja"] == (
        f"Analiza posture i procjena stanja 60 € Polazna procjena prije programa {LAW}: 60 €")
    assert seen["ABC edukativni paketi"] == (
        f"ABC of Fitness 150 € Osnove treninga {LAW}: 150 € ABC of Nutrition 200 € Osnove prehrane {LAW}: 200 € "
        f"ABC of Spine 200 € Zdravlje leđa {LAW}: 200 €")
    assert seen["E-knjige"] == f"E-book: Bolna leđa 29 € Digitalno izdanje {LAW}: 29 €"
    assert seen["QMove · Online članarina"].startswith(
        "QMove START Mjesečno 50 € / mjesečno Bazna cijena na 1.12.2026.: 50 € Godišnja pretplata na upit QMove PRO ")
    assert seen["Prehrana"] == (f"MojiMakrosi uz dvoranu 3 € Cijena po mjesecu {LAW}: 3 € "
                                f"MojiMakrosi uz online 5 € Cijena po mjesecu {LAW}: 5 €")
    assert "„od” ovise o programu" in seen["Napomene"] and "radna verzija" not in seen["Napomene"]
    page = main_of(TestClient(app))
    assert "data-period" not in page and 'class="period"' not in page
    # the plan gate's alert and older links lead to a plan's line
    for key in ("grupni", "individualni", "poluindividualni", "reformer", "rehabilitacija", "prehrana",
                "online", "online-pro", "online-elite"):
        assert page.count(f'id="plan-{key}"') == 1, key
    assert len(re.findall(r'class="card cj-tile"', page)) == len(PAKETI) + 3


def test_nothing_on_it_pays_or_books_whoever_is_looking(monkeypatch):
    """The gym owner's decision: no button, no form and no window, for a
    visitor, a member with and without plans, and with Stripe on. Two
    links, in one sentence: to the plans on the front page and to the
    contact. It never asks Stripe."""
    his_lines()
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
            assert not re.search(r"<(form|button|input)\b", page) and "data-window" not in page
            assert "/uplata/" not in page and "/pretplata/" not in page and "/placanje/" not in page
            assert re.findall(r'<a [^>]*href="([^"]+)"', page) == ["/#dvorana", "/#kontakt"]
            assert "Plan biraš na početnoj stranici. Za ostale usluge javi se treneru." in read(page)
            assert 'id="winDlg"' not in c.get("/cjenik").text
            assert "data-copy" not in page                             # no editor markup


def test_a_members_running_plans_say_they_are_his():
    """Words beside the name, whoever sold it: the group's and prehrana's
    in their headings, a QMove programme only when it is his. A plan that
    ran out says nothing; a visitor has none."""
    his_lines()
    uid = make_user("ivan@test.local", plans=("grupni", "individualni", "poluindividualni", "prehrana"))
    db.record_payment(uid, "online", tier="pro")
    db.record_payment(uid, "reformer", slots=3)
    with db.session_scope() as s:
        m = s.query(Membership).filter_by(user_id=uid, plan="poluindividualni").one()
        m.next_payment = date(2025, 1, 1)
    mine = "✓ Tvoj plan"
    assert mine not in main_of(TestClient(app))
    c = client_for("ivan@test.local")
    page = main_of(c)
    assert page.count(mine) == 5
    heads = list(sections(c))
    assert f"Grupni treninzi {mine}" in heads and f"Prehrana {mine}" in heads
    assert mine in line_of(c, "individualni") and mine in line_of(c, "reformer")
    assert mine not in line_of(c, "poluindividualni") and mine not in line_of(c, "rehabilitacija")
    assert f"QMove PRO {mine}" in sections(c)["QMove · Online članarina"]


def test_a_plans_number_is_one_text_on_every_page_and_his_lines_are_his_alone():
    """A plan's price on the list is the price the rest of the app prints,
    so retyping it changes both; its first bazna cijena stays his to
    retype. The pakets' are the list's own."""
    uid = make_user("ivan@test.local")
    db.record_payment(uid, "reformer", slots=2)
    make_user("trener@test.local", is_trainer=True)
    t, ivan = client_for("trener@test.local"), client_for("ivan@test.local")
    assert t.post("/copy/price.reformer.amount", data={"text": "45"}).json()["ok"]
    assert f"45 € Cijena po treningu {LAW}: 40 €" in read(line_of(ivan, "reformer"))
    assert '<span class="t">45</span> €' in ivan.get("/moja-clanarina").text
    assert t.post("/copy/plan.reformer.name", data={"text": "Reformer pilates"}).json()["ok"]
    assert "Reformer pilates" in line_of(ivan, "reformer") and "Reformer pilates" in ivan.get("/moja-clanarina").text
    assert t.post("/copy/cjenik.grupni8.price", data={"text": "65"}).json()["ok"]
    assert f"8 treninga mjesečno 65 € 7,50 € po treningu {LAW}: 60 €" in sections(ivan)["Grupni treninzi"]
    # a note emptied leaves no empty line for a member; a price comes back
    assert t.post("/copy/cjenik.reformer.note", data={"text": " "}).json()["text"] == ""
    assert "cj-note" not in line_of(ivan, "reformer")
    assert t.post("/copy/cjenik.grupni8.price", data={"text": ""}).json()["text"] == "60"
    editor = main_of(t)
    for key in ("cjenik.title", "cjenik.lead", "cjenik.how", "cjenik.how_contact", "cjenik.h.abc",
                "cjenik.grupni16.per", "cjenik.grupni16.base", "plan.rehabilitacija.name",
                "price.rehabilitacija.amount", "price.rehabilitacija.base", "cjenik.rehabilitacija.note",
                "price.base_label", "price.base_label_online", "offer.online2.title", "addon.online"):
        assert f'data-copy="{key}"' in editor, key


def test_qmoves_prices_name_their_release_and_every_other_the_laws_day():
    """The owner: "change the bazna cijena date on the qmove start, pro and
    elite to 1.12.2026. since that is the date when these are released":
    on the list, the front page, the confirmation and a member's own plan;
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
    qmove = sections(TestClient(app))["QMove · Online članarina"]
    assert qmove.count(release) == 6 and LAW not in qmove
    assert f"od 30 € / mjesečno {release}: od 30 €" in qmove.replace("  ", " ") or f"od 30 € {release}: od 30 €" in qmove
    home = TestClient(app).get("/").text
    usluge = home[home.index('id="usluge"'):home.index("</section>", home.index('id="usluge"'))]
    assert usluge.count(release) == 6 and LAW not in usluge
    sara = client_for("sara@test.local")
    assert release in sara.get("/pretplata/pro").text and LAW not in sara.get("/pretplata/pro").text
    own = client_for("ivan@test.local").get("/moja-clanarina").text
    assert release in own and LAW not in own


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


# ---------- the lines staff add ----------

def test_only_staff_add_retype_and_delete_the_lines():
    """The routes and the virtual keys are staff's; a section that is none
    and a field a line does not have are refused."""
    his_lines()
    make_user("sara@test.local")
    make_user("studio@test.local", is_trainer=True)
    make_user("trener@test.local")                                 # the owner, no trainer's flag
    first = db.price_items()["terapije"][0].id
    for c, refused, unsaved in ((TestClient(app), 303, 401), (client_for("sara@test.local"), 403, 403)):
        for path, data in (("/cjenik/stavka/nova", {"section": "abc"}), (f"/cjenik/stavka/{first}/obrisi", {})):
            assert c.post(path, data=data, follow_redirects=False).status_code == refused, path
        assert c.post(f"/copy/cjenik.{first}.price", data={"text": "1"}).status_code == unsaved
    assert sum(map(len, db.price_items().values())) == 8 and db.price_item(first).price == "30"

    t = client_for("studio@test.local")
    for c in (t, client_for("trener@test.local")):
        r = c.post("/cjenik/stavka/nova", data={"section": "abc"}, follow_redirects=False)
        assert r.headers["location"] == "/cjenik#cj-abc"
    assert [i.name for i in db.price_items()["abc"]][-2:] == ["Nova usluga", "Nova usluga"]
    for bad in ("", "grupni", "x"):
        r = t.post("/cjenik/stavka/nova", data={"section": bad}, follow_redirects=False)
        assert "error=" in r.headers["location"], bad
    for key in (f"cjenik.{first}.section", f"cjenik.{first}.position", f"cjenik.{first}.id", "cjenik.999999.name",
                f"cjenik.0{first}.name"):
        assert t.post(f"/copy/{key}", data={"text": "x"}).status_code == 404, key
    r = t.post(f"/copy/cjenik.{first}.name", data={"text": "x" * (copy.CAP + 1)})
    assert r.status_code == 400 and db.price_item(first).name == "Tecar tretman"

    r = t.post(f"/cjenik/stavka/{first}/obrisi", follow_redirects=False)
    assert r.headers["location"] == "/cjenik#cj-terapije" and db.price_item(first) is None
    assert t.post(f"/cjenik/stavka/{first}/obrisi", follow_redirects=False).headers["location"] == "/cjenik"
    assert t.post(f"/copy/cjenik.{first}.name", data={"text": "x"}).status_code == 404


def test_a_new_lines_first_price_is_its_bazna_cijena_on_the_day_it_is_added(monkeypatch):
    """The law's base of a service first offered after 10.9.2026 is its
    price that day: the first number typed is the base, dated the day the
    line was added, and a later price leaves it alone. While there is no
    number, no bazna cijena prints."""
    monkeypatch.setattr(config, "today", lambda: date(2027, 1, 15))
    make_user("trener@test.local", is_trainer=True)
    t, guest = client_for("trener@test.local"), TestClient(app)
    t.post("/cjenik/stavka/nova", data={"section": "procjena"})
    item = db.price_items()["procjena"][0]
    assert (item.price, item.base_price, item.base_label) == ("na upit", "", "Bazna cijena na 15.1.2027.")
    key = f"cjenik.{item.id}"
    assert sections(guest)["Procjena stanja"] == "Nova usluga na upit Kratki opis — klikni i upiši."

    assert t.post(f"/copy/{key}.name", data={"text": "Masaža"}).json() == {"ok": True, "text": "Masaža", "default": False}
    r = t.post(f"/copy/{key}.price", data={"text": "45"}).json()
    assert r == {"ok": True, "text": "45", "default": False, "also": [{"key": f"{key}.base_price", "text": "45"}]}
    said = "Masaža {} Kratki opis — klikni i upiši. Bazna cijena na 15.1.2027.: 45 €"
    assert sections(guest)["Procjena stanja"] == said.format("45 €")
    assert "also" not in t.post(f"/copy/{key}.price", data={"text": "od 50 €"}).json()
    assert sections(guest)["Procjena stanja"] == said.format("od 50 €")
    # an emptied note leaves no line; Zadano puts a placeholder back
    t.post(f"/copy/{key}.note", data={"text": ""})
    assert "cj-note" not in main_of(guest).split("cj-procjena", 1)[1].split("</section>")[0]
    assert t.post(f"/copy/{key}.price", data={"text": "", "reset": "1"}).json()["text"] == "na upit"


def test_a_section_with_no_lines_is_the_editors_alone():
    """A reader gets no heading over nothing; the editor's is hidden until
    edit mode, where he can add to it. A plan's section always shows."""
    make_user("trener@test.local", is_trainer=True)
    seen = sections(TestClient(app))
    for gone in ("Procjena stanja", "ABC edukativni paketi", "E-knjige"):
        assert gone not in seen, gone
    assert "Kineziterapija i terapije" in seen and "Individualni i mali grupni treninzi" in seen
    editor = main_of(client_for("trener@test.local"))
    assert editor.count('<section class="cj-sec is-empty"') == 3
    assert editor.count('action="/cjenik/stavka/nova"') == len(PRICE_SECTIONS)
    assert re.findall(r'name="section" value="(\w+)"', editor) == list(PRICE_SECTIONS)


def test_the_lines_never_pass_their_cap_however_many_are_added_at_once():
    """Four taps at once with room for one: one line more, and no two on
    one position (db.add_price_item counts under the table's lock). At the
    cap the page offers no more, and the route says why."""
    make_user("trener@test.local", is_trainer=True)
    for _ in range(db.MAX_PRICE_ITEMS - 1):
        assert db.add_price_item("abc", None) is not None
    gate, got = threading.Barrier(4), []

    def add():
        gate.wait()
        got.append(db.add_price_item("terapije", None))

    threads = [threading.Thread(target=add) for _ in range(4)]
    [x.start() for x in threads]
    [x.join() for x in threads]
    assert sorted(x is None for x in got) == [False, True, True, True]
    with db.session_scope() as s:
        assert [i.position for i in s.query(PriceItem).order_by(PriceItem.position)] == list(range(1, db.MAX_PRICE_ITEMS + 1))
    t = client_for("trener@test.local")
    assert 'action="/cjenik/stavka/nova"' not in main_of(t)
    r = t.post("/cjenik/stavka/nova", data={"section": "abc"}, follow_redirects=False)
    assert "error=Najvi" in r.headers["location"] and r.headers["location"].endswith("#cj-abc")


def test_the_migration_brings_the_eight_lines_and_the_reminders_day():
    """d4b7e2c9a610 on tables as they were before it: the gym owner's eight
    lines, in his order, each base its price on 10.9.2026, the same as the
    app's own list; a section that is none is refused; and no member has
    put the questionnaire off. Its downgrade takes both away."""
    path = pathlib.Path(__file__).resolve().parent.parent / "alembic" / "versions" / "d4b7e2c9a610_price_items.py"
    spec = importlib.util.spec_from_file_location(path.stem, path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    assert migration.down_revision == "a9d4e1c7b356" and migration.LINES == copy.PRICE_ITEM_EXAMPLES
    make_user("sara@test.local")
    with db.engine.connect() as conn:
        with conn.begin() as tx:
            with Operations.context(MigrationContext.configure(conn)):
                migration.downgrade()
                assert conn.execute(sa_text("SELECT to_regclass('price_items')")).scalar() is None
                assert "upitnik_remind_on" not in {c["name"] for c in sa_inspect(conn).get_columns("users")}
                migration.upgrade()
            rows = conn.execute(sa_text("SELECT section, name, note, price FROM price_items ORDER BY position")).all()
            assert tuple(map(tuple, rows)) == copy.PRICE_ITEM_EXAMPLES
            assert conn.execute(sa_text("SELECT count(*) FROM price_items WHERE base_price = price AND base_label = :l"),
                                {"l": LAW}).scalar() == 8
            assert conn.execute(sa_text("SELECT count(*) FROM users WHERE upitnik_remind_on IS NULL")).scalar() == 1
            with pytest.raises(IntegrityError, match="ck_price_items_section"), conn.begin_nested():
                conn.execute(sa_text("INSERT INTO price_items (section, position) VALUES ('grupni', 99)"))
            tx.rollback()
