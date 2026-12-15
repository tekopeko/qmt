"""Paying to the studio's account, an online tier's confirmation, and the
login window that leads back to both (30.11.2026).

The owner: "a popup contact window which will disply Amir's contact number and
the account info with the IBAN etc to which the users will transfer the money
… a user can select a number of slots he wants to book and the payement
details will update for him", "a qr code for scan to pay option in the bank
apps", and for the online tiers "a popup window … like the one shape club
has". Members alone see the account. A wrong amount, reference or account
sends somebody's money astray, so those are asked exactly: the payload against
the specification's own example, the amounts as printed, copied and scanned.
The termini themselves are tests/test_termini.py's.

The only IBAN here is that specification's example.
"""

from __future__ import annotations

import importlib.util
import io
import os
import pathlib
import re
import threading
import time
from datetime import date
from decimal import Decimal
from html import unescape
from urllib.parse import unquote

os.environ["DATABASE_URL"] = "postgresql+psycopg:///qmt_test"
os.environ["ALLOWED_EMAILS"] = "ivan@test.local,ana@test.local"
os.environ["OWNER_EMAIL"] = "trener@test.local"

import httpx
import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi.testclient import TestClient
from sqlalchemy import text as sa_text

from qmt import auth, config, copy, db, mailer, payments, uplatnica
from qmt.models import PAKETI, PAY_PLANS, PRICE_KEYS, SLOT_PLANS, SLOTS_MAX, Base, GymCard, Membership, PaymentDetails, User
from qmt.web import app as web
from qmt.web.app import app

PORT = 8117
IBAN = "HR1210010051863000160"                    # the specification's example
PRICES = {"grupni:8": ("60", "55"), "grupni:12": ("70", "70"), "grupni:16": ("80", "80"),
          "individualni": ("35", "35"), "rehabilitacija": ("35.50", "35"), "reformer": ("40", "40")}


@pytest.fixture(autouse=True)
def clean_db():
    Base.metadata.drop_all(db.engine)
    Base.metadata.create_all(db.engine)
    yield


def make_user(email: str, is_trainer: bool = False) -> int:
    u = db.create_user(email, email.split("@")[0], auth.hash_password("lozinka123"))
    db.mark_email_verified(email)
    db.update_profile(u.id, email.split("@")[0], "Čović", date(1990, 1, 1), "")
    if is_trainer:
        with db.session_scope() as s:
            s.get(User, u.id).is_trainer = True
            s.get(User, u.id).is_admin = True      # the trainer here is Amir, an admin since 15.12.2026 (tests/test_uloge.py)
    return u.id


def client_for(email: str) -> TestClient:
    c = TestClient(app)
    r = c.post("/login", data={"email": email, "password": "lozinka123"}, follow_redirects=False)
    assert r.status_code == 303, "login failed"
    return c


def set_details(by: int, **changes) -> str:
    values = {"recipient": "Primjer obrt", "street": "Ulica 1", "place": "10000 Zagreb", "iban": IBAN,
              "phone": "+385 91 000 0000",
              "prices": {k: (Decimal(p), Decimal(b)) for k, (p, b) in PRICES.items()}}
    return db.save_payment_details(by, **{**values, **changes})


def fields_of(html: str) -> dict[str, str]:
    """The window's values as they go to the clipboard, by their caption."""
    return {unescape(dt): unescape(raw) for dt, raw in re.findall(
        r"<dt>.*?>([^<]+)</span></dt>\s*<dd><span class=\"pay-v\"[^>]*data-raw=\"([^\"]*)\"", html)}


# ---------- the transfer and its code (uplatnica.py) ----------

def test_the_code_s_text_is_the_specification_s_own_example_but_for_what_the_app_has_not():
    """The specification's worked example, field by field. The app knows no
    address of the payer, and has one model and one purpose: those four
    fields differ, everything else is the example's."""
    example = ("HRVHUB30\nEUR\n000000000012355\nŽELJKO SENEKOVIĆ\nIVANEČKA ULICA 125\n42000 VARAŽDIN\n2DBK d.d.\n"
               "ALKARSKI PROLAZ 13B\n21230 SINJ\nHR1210010051863000160\nHR01\n7269-68499637766-00019\nCOST\n"
               "Troškovi za 1. mjesec").split("\n")
    mine = uplatnica.Transfer("ŽELJKO SENEKOVIĆ", "2DBK d.d.", "ALKARSKI PROLAZ 13B", "21230 SINJ", IBAN,
                              Decimal("123.55"), "7269-68499637766-00019", "Troškovi za 1. mjesec").text().split("\n")
    assert len(mine) == len(example) == 14
    example[4:6], example[10], example[12] = ["", ""], "HR00", "SCVE"
    assert mine == example


def test_a_transfer_s_text_holds_only_what_the_code_may_carry():
    t = uplatnica.Transfer("Žána – Müller & sin_" + "a" * 40, "R" * 40, "U" * 40, "M" * 40, IBAN, Decimal("0.01"),
                           "9" * 30, "Opis\nu dva reda" + "o" * 40).text().split("\n")
    assert len(t) == 14                                                          # a line break typed is no field
    assert t[2] == "000000000000001"
    assert t[3] == ("Žana - Muller i sin-" + "a" * 40)[:30]
    assert [len(x) for x in (t[6], t[7], t[8], t[11], t[13])] == [25, 27, 27, 22, 35]
    assert t[13].startswith("Opis u dva reda")
    for line in t:
        assert set(line) <= uplatnica.ALLOWED
    assert uplatnica.clean("  a \t b😀  ", 30) == "a b"
    assert uplatnica.clean("čćžšđ ČĆŽŠĐ dž", 30) == "čćžšđ ČĆŽŠĐ dž"


def test_no_transfer_without_a_right_amount_and_account():
    def text(amount="10", iban=IBAN):
        return uplatnica.Transfer("A", "B", "", "", iban, Decimal(amount), "1-1-8", "C").text()

    assert text().split("\n")[2] == "000000000001000"
    for bad in ({"amount": "0"}, {"amount": "-5"}, {"iban": ""}, {"iban": "HR1210010051863000161"},
                {"iban": "HR12 1001 0051 8630 0016 0"}):
        with pytest.raises(ValueError):
            text(**bad)


def test_an_iban_is_read_with_spaces_and_refused_when_a_digit_is_wrong():
    assert uplatnica.read_iban(" hr12 1001 0051 8630 0016 0 ") == IBAN
    assert uplatnica.spaced(IBAN) == "HR12 1001 0051 8630 0016 0"
    for i in range(4, len(IBAN)):                                   # every single digit mistyped
        wrong = IBAN[:i] + str((int(IBAN[i]) + 1) % 10) + IBAN[i + 1:]
        assert uplatnica.read_iban(wrong) is None, wrong
    for i in range(4, len(IBAN) - 1):                               # every two neighbours swapped
        if IBAN[i] != IBAN[i + 1]:
            assert uplatnica.read_iban(IBAN[:i] + IBAN[i + 1] + IBAN[i] + IBAN[i + 2:]) is None
    for bad in ("", "HR", IBAN[:-1], IBAN + "0", "DE89370400440532013000", "HR12100100518630001٦0", "HR" + "x" * 19):
        assert uplatnica.read_iban(bad) is None, bad


def test_the_code_is_the_kind_the_specification_asks_for():
    """9 data columns, error correction level 4, binary encoding, black on
    white at 3 : 1, a quiet zone round it; the data words, put back
    together, are the text's bytes."""
    from PIL import Image

    text = uplatnica.Transfer("Ivan Čović", "Primjer obrt", "Ulica 1", "10000 Zagreb", IBAN, Decimal("200"),
                              "3-5-5", "Reformer 5 termina").text()
    rows = uplatnica.code_rows(text)
    assert {len(r) for r in rows} == {9 + 4}                         # the start, the row's two, the stop
    assert 3 <= len(rows) <= 90

    from pdf417gen import compaction
    data = text.encode("utf-8")
    words = list(compaction.compact_bytes(data))
    back = bytearray()
    for i in range(0, len(data) // 6 * 5, 5):                        # five words to six bytes, base 900
        number = 0
        for w in words[i:i + 5]:
            number = number * 900 + w
        back += number.to_bytes(6, "big")
    back += bytes(words[len(data) // 6 * 5:])
    assert bytes(back) == data

    img = Image.open(io.BytesIO(uplatnica.code_png(text, scale=4)))
    assert img.format == "PNG" and img.mode == "1"
    width, height = img.size
    assert width == 4 * (17 * (9 + 3) + 18) + 2 * 40                  # 17 modules a word, 18 the stop
    assert height == len(rows) * 3 * 4 + 2 * 40
    black = img.convert("L").point(lambda v: 255 - v).getbbox()
    assert black == (40, 40, width - 40, height - 40)                # the quiet zone is white


def test_amounts_and_references_as_people_read_them():
    assert [uplatnica.euros(Decimal(x)) for x in ("35", "35.00", "199.5", "1000")] == ["35", "35", "199,50", "1000"]
    assert uplatnica.reference(28, "reformer", 10) == "28-5-10"
    # fixed for good: they are on people's statements
    assert uplatnica.PLAN_NO == {"grupni": 1, "individualni": 2, "poluindividualni": 3, "rehabilitacija": 4,
                                 "reformer": 5}
    assert PAY_PLANS == ("grupni",) + SLOT_PLANS and set(PAY_PLANS) <= set(uplatnica.PLAN_NO)
    assert len(uplatnica.reference(2 ** 31 - 1, "reformer", SLOTS_MAX)) <= uplatnica.REFERENCE_MAX


# ---------- the window (/uplata/<plan>) ----------

def test_the_window_adds_up_the_termini_and_says_where_to_pay():
    """"a user can select a number of slots he wants to book and the
    payement details will update for him"."""
    staff, uid = make_user("trener@test.local", is_trainer=True), make_user("ivan@test.local")
    set_details(staff)
    c = client_for("ivan@test.local")
    r = c.get("/uplata/reformer?n=5")
    assert r.status_code == 200 and r.headers["cache-control"] == "private, no-store"
    html = unescape(r.text)
    assert '<span data-f="total">200</span> €' in html and '<span data-f="sum">5 × 40 €</span>' in html
    assert fields_of(r.text) == {
        "Primatelj": "Primjer obrt", "IBAN": IBAN, "Iznos": "200,00",
        "Model i poziv na broj": f"{uid}-5-5", "Opis plaćanja": "Reformer 5 termina"}
    assert "HR12 1001 0051 8630 0016 0" in html and f"HR00 {uid}-5-5" in html
    assert 'href="tel:+385910000000"' in html and f"mailto:{config.STUDIO_EMAIL}" in html
    # one termin, its case, no sum
    one = unescape(c.get("/uplata/reformer").text)
    assert 'data-n="1"' in one and "Reformer 1 termin<" in one and '<span data-f="sum"></span>' in one
    # a price in cents, a bazna cijena of its own
    reh = unescape(c.get("/uplata/rehabilitacija?n=3").text)
    assert '<span data-f="total">106,50</span>' in reh and '<span data-f="sum">3 × 35,50 €</span>' in reh
    assert '<span data-f="base">35</span> € <span class="t">/ termin</span>' in reh
    assert fields_of(c.get("/uplata/rehabilitacija?n=2").text)["Opis plaćanja"] == "Kineziterapija 2 termina"


def test_the_group_s_window_takes_its_three_pakets_and_opens_on_the_member_s_own():
    staff, uid = make_user("trener@test.local", is_trainer=True), make_user("ivan@test.local")
    set_details(staff)
    c = client_for("ivan@test.local")
    html = c.get("/uplata/grupni").text
    assert re.findall(r'type="radio" name="n" value="(\d+)"( checked)?', html) == [("8", " checked"), ("12", ""), ("16", "")]
    assert fields_of(html)["Iznos"] == "60,00" and '<span data-f="base">55</span>' in html
    db.record_payment(uid, "grupni", sessions_per_cycle=12)
    html = c.get("/uplata/grupni").text
    assert 'data-n="12"' in html and fields_of(html) == {
        "Primatelj": "Primjer obrt", "IBAN": IBAN, "Iznos": "70,00", "Model i poziv na broj": f"{uid}-1-12",
        "Opis plaćanja": "Grupni trening 12 treninga"}
    # the page never adds a paket up: its price is the whole one
    for n, total in zip(PAKETI, ("60", "70", "80")):
        assert c.get(f"/uplata/grupni/podaci?n={n}").json()["total"] == total


def test_a_number_the_window_does_not_take_is_never_priced():
    make_user("ivan@test.local")
    set_details(make_user("trener@test.local", is_trainer=True))
    c = client_for("ivan@test.local")
    for n in ("0", "-1", "1.5", str(SLOTS_MAX + 1), "999999999", "pet", "٥", "1 OR 1"):
        assert c.get(f"/uplata/reformer/podaci", params={"n": n}).status_code == 400, n
        assert c.get("/uplata/reformer/kod.png", params={"n": n}).status_code == 404, n
        assert 'data-n="1"' in c.get("/uplata/reformer", params={"n": n}).text, n      # the page: what it opens with
    assert c.get("/uplata/reformer/podaci").status_code == 400
    for n in ("1", "9", "20"):
        assert c.get("/uplata/grupni/podaci", params={"n": n}).status_code == 400
        assert c.get("/uplata/grupni/kod.png", params={"n": n}).status_code == 404
    assert c.get("/uplata/reformer/podaci", params={"n": SLOTS_MAX}).json()["total"] == str(40 * SLOTS_MAX)
    # a plan with no window (poluindividualni's is the owner's open question)
    for plan in ("poluindividualni", "online", "x"):
        assert c.get(f"/uplata/{plan}").status_code == 404
        assert c.get(f"/uplata/{plan}/kod.png?n=1").status_code == 404
        assert c.get(f"/uplata/{plan}/podaci?n=1").status_code == 400


def test_the_script_s_amounts_and_the_code_are_the_page_s():
    """What the script writes into the window, and what the code carries,
    is what the page of that number prints."""
    uid = make_user("ivan@test.local")
    set_details(make_user("trener@test.local", is_trainer=True))
    c = client_for("ivan@test.local")
    for plan, n in (("reformer", 7), ("individualni", 1), ("rehabilitacija", 21), ("grupni", 16)):
        r = c.get(f"/uplata/{plan}/podaci?n={n}")
        assert r.headers["cache-control"] == "private, no-store"
        d, page = r.json(), unescape(c.get(f"/uplata/{plan}?n={n}").text)
        assert d["ready"] is True and d["n"] == n
        for key in ("total", "sum", "base", "reference", "description"):
            assert f'data-f="{key}"' in page and f">{d[key]}</span>" in page, (plan, key)
        assert f'>{d["amount"]} €</span>' in page
        view = web._pay_view(db.get_user(uid), plan, n)
        code = c.get(f"/uplata/{plan}/kod.png?n={n}")
        assert code.headers["content-type"] == "image/png" and code.headers["cache-control"] == "private, no-store"
        assert "content-disposition" not in code.headers
        assert code.content == uplatnica.code_png(view["transfer"].text())
        lines = view["transfer"].text().split("\n")
        assert lines[2] == f'{int(Decimal(d["amount"].replace(",", ".")) * 100):015d}' and lines[9] == IBAN
        assert lines[3] == "ivan Čović" and lines[11] == f'{uid}-{uplatnica.PLAN_NO[plan]}-{n}'
        assert lines[13] == d["description"]
    saved = c.get("/uplata/reformer/kod.png?n=7&spremi=1")
    assert saved.headers["content-disposition"] == 'attachment; filename="uplata-reformer-7.png"'


def test_a_visitor_is_sent_to_log_in_and_never_sees_the_account():
    """"Yes, logged in members only. If a visitor who is not logged in
    presses the same button, he should be redirected to sign in"."""
    set_details(make_user("trener@test.local", is_trainer=True))
    make_user("ivan@test.local")
    c = TestClient(app)
    r = c.get("/uplata/reformer?n=5", follow_redirects=False)
    assert r.status_code == 303 and unquote(r.headers["location"]) == "/login?next=/uplata/reformer"
    assert c.get("/uplata/reformer?okvir=1", follow_redirects=False).status_code == 303
    assert c.get("/uplata/reformer/podaci?n=5").status_code == 401
    assert c.get("/uplata/reformer/kod.png?n=5").status_code == 404
    for path in ("/", "/login", "/kontakt"):
        html = c.get(path).text
        assert IBAN not in html and "HR12 1001" not in html and "Primjer obrt" not in html
    # each card's button on the landing: the login window, and back to its plan's
    with db.session_scope() as s:
        s.add(GymCard(position=1, title="Grupa", plans="grupni"))
    home = c.get("/").text
    assert 'id="winDlg"' not in home and "data-window" not in home
    for key in ("grupni", "online-start", "online-pro", "online-elite"):
        assert re.search(rf'href="/login\?next=[^"]*" data-auth="login" data-next="/\?plan={key}"', home), key


def test_without_an_account_or_a_price_the_window_is_the_contact_alone():
    staff = make_user("trener@test.local", is_trainer=True)
    make_user("ivan@test.local")
    c = client_for("ivan@test.local")

    def contact_only(plan: str, phone: str) -> None:
        html = unescape(c.get(f"/uplata/{plan}").text)
        assert "Za uplatu se javi treneru." in html and f'href="tel:{phone}"' in html
        assert 'class="pay-rows"' not in html and "kod.png" not in html and 'class="pay-n"' not in html
        assert c.get(f"/uplata/{plan}/kod.png?n=8").status_code == 404
        assert c.get(f"/uplata/{plan}/podaci?n=8").json() == {"ready": False, "n": 8}

    studio = config.STUDIO_PHONE.replace(" ", "")
    for plan in PAY_PLANS:                                           # no row at all
        contact_only(plan, studio)
    set_details(staff, iban="", recipient="", phone="")              # as the migration leaves it, but for the phone
    contact_only("reformer", studio)
    prices = {k: (Decimal(p), Decimal(b)) for k, (p, b) in PRICES.items() if k not in ("reformer", "grupni:8")}
    set_details(staff, prices=prices)
    contact_only("reformer", "+385910000000")
    contact_only("grupni", "+385910000000")
    assert c.get("/uplata/grupni/podaci?n=12").json()["ready"] is True
    assert c.get("/uplata/individualni/podaci?n=8").json()["ready"] is True


def test_prices_stored_wrongly_are_no_prices():
    """A price that cannot be read must cost nothing but its window."""
    for bad in ("", "x", "[]", "null", '{"reformer": 40}', '{"reformer": ["a", "b"]}', '{"reformer": []}'):
        assert PaymentDetails(prices=bad).price_table == {}, bad
    assert PaymentDetails(prices='{"reformer": ["40", "38"], "online": ["1", "1"]}').price_table == {
        "reformer": (Decimal("40"), Decimal("38"))}


# ---------- "Podaci za uplatu" (/clanarine/podaci) ----------

def form_of(**changes) -> dict[str, str]:
    data = {"recipient": "Primjer obrt", "street": "Ulica 1", "place": "10000 Zagreb",
            "iban": "HR12 1001 0051 8630 0016 0", "phone": "+385 91 000 0000"}
    for k, (p, b) in PRICES.items():
        data[f"price_{k}"], data[f"base_{k}"] = p, b
    return {**data, **changes}


@pytest.fixture
def mails(monkeypatch):
    sent: list[tuple] = []
    monkeypatch.setattr(mailer, "_send", lambda to, subject, html, text=None: sent.append((to, subject, html)) or True)
    return sent


def test_staff_alone_set_the_account_and_the_owner_hears_of_each_change(mails):
    """Whoever gets into a staff account could send the members' money to
    himself: the owner learns of every change of the IBAN, whoever made
    it, and never from an email that carries the whole number."""
    make_user("trener@test.local")                                   # OWNER_EMAIL
    make_user("amir@test.local", is_trainer=True)
    make_user("ivan@test.local")
    for who, code in ((TestClient(app), 303), (client_for("ivan@test.local"), 403)):
        assert who.get("/clanarine/podaci", follow_redirects=False).status_code == code
        assert who.post("/clanarine/podaci", data=form_of(), follow_redirects=False).status_code == code
    assert db.payment_details() is None

    amir = client_for("amir@test.local")
    assert '<a' in amir.get("/clanarine").text and 'href="/clanarine/podaci"' in amir.get("/clanarine").text
    r = amir.post("/clanarine/podaci", data=form_of(), follow_redirects=False)
    assert r.status_code == 303 and "spremljeni" in unquote(r.headers["location"])
    d = db.payment_details()
    assert (d.recipient, d.street, d.place, d.iban, d.phone) == (
        "Primjer obrt", "Ulica 1", "10000 Zagreb", IBAN, "+385 91 000 0000")
    assert d.price_table == {k: (Decimal(p), Decimal(b)) for k, (p, b) in PRICES.items()}
    (to, subject, html), = mails
    assert to == "trener@test.local" and "račun" in subject
    assert "nema" in html and "…0160" in html and "amir" in html
    assert IBAN not in html and "1001005186" not in html.replace(" ", "")

    # saved again as it is, or with another price: no email
    page = unescape(amir.get("/clanarine/podaci").text)
    assert 'value="HR12 1001 0051 8630 0016 0"' in page and 'name="price_rehabilitacija" value="35,50"' in page
    amir.post("/clanarine/podaci", data=form_of(**{"price_reformer": "45", "recipient": "Drugi obrt"}))
    assert db.payment_details().price_table["reformer"] == (Decimal("45"), Decimal("40")) and len(mails) == 1
    # emptied: an email again
    amir.post("/clanarine/podaci", data=form_of(iban="", recipient=""))
    assert db.payment_details().iban == "" and len(mails) == 2 and "…0160" in mails[1][2]


def test_an_email_that_fails_does_not_undo_the_save(monkeypatch):
    make_user("trener@test.local", is_trainer=True)

    def broken(*_):
        raise RuntimeError("no mail")

    monkeypatch.setattr(mailer, "_send", broken)
    c = client_for("trener@test.local")
    assert c.post("/clanarine/podaci", data=form_of(), follow_redirects=False).status_code == 303
    assert db.payment_details().iban == IBAN


def test_a_wrong_account_or_price_is_refused_whole_and_nothing_typed_is_lost(mails):
    staff = make_user("trener@test.local", is_trainer=True)
    set_details(staff)
    c = client_for("trener@test.local")
    for changes, says in (
            ({"iban": "HR12 1001 0051 8630 0016 1"}, "IBAN nije ispravan"),
            ({"iban": "DE89370400440532013000"}, "IBAN nije ispravan"),
            ({"iban": ""}, "i primatelja i IBAN"),
            ({"recipient": "  "}, "i primatelja i IBAN"),
            ({"price_reformer": "četrdeset"}, "Reformer — jedan termin: cijena mora biti broj"),
            ({"price_reformer": "0"}, "cijena mora biti broj"),
            ({"price_grupni:12": "-70"}, "Grupni trening — 12 treninga: cijena mora biti broj"),
            ({"price_reformer": "99999"}, "cijena mora biti broj"),
            ({"base_reformer": "40,123"}, "cijena mora biti broj"),
            ({"price_reformer": "", "base_reformer": "40"}, "Reformer — jedan termin: upiši i cijenu")):
        r = c.post("/clanarine/podaci", data=form_of(street="Nova ulica 7", **changes), follow_redirects=False)
        page = unescape(r.text)
        assert r.status_code == 400 and says in page, changes
        assert 'value="Nova ulica 7"' in page
        for name, value in changes.items():
            if value.strip() and name != "recipient":
                assert f'name="{name}" value="{value}"' in page or f'value="{value}"' in page, name
        d = db.payment_details()
        assert d.street == "Ulica 1" and d.iban == IBAN and d.price_table["reformer"] == (Decimal("40"), Decimal("40"))
    assert mails == []
    # how people type an amount; an empty bazna cijena is the price's own; an empty price none
    c.post("/clanarine/podaci", data=form_of(**{
        "price_reformer": " 42,5 € ", "base_reformer": "", "price_individualni": "", "base_individualni": ""}))
    table = db.payment_details().price_table
    assert table["reformer"] == (Decimal("42.50"), Decimal("42.50")) and "individualni" not in table


def test_two_saves_at_once_each_report_the_account_they_replaced():
    """Under the row's lock: A → B and B → C, never A → B and A → C (a
    change of the account nobody would hear of). Here on an empty table,
    where the row itself has to be made by one of them."""
    staff = make_user("trener@test.local", is_trainer=True)
    # two more right IBANs, made here: no real account
    others = [f"HR{98 - int(f'{n:017d}' + '172700') % 97:02d}{n:017d}" for n in (111, 222)]
    assert all(uplatnica.read_iban(x) == x for x in others)
    ibans, seen, gate = [IBAN, *others], [], threading.Barrier(3)

    def save(iban: str) -> None:
        gate.wait()
        seen.append((set_details(staff, iban=iban), iban))

    threads = [threading.Thread(target=save, args=(i,)) for i in ibans]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=20)
    assert len(seen) == 3
    chain, at = [], ""                                               # from no account, one change after another
    for _ in range(3):
        step = next(s for s in seen if s[0] == at)
        chain.append(step); at = step[1]
    assert sorted(chain) == sorted(seen) and db.payment_details().iban == at


# ---------- what a gym card's button opens ----------

def test_a_gym_card_s_button_opens_its_plan_s_window_and_staff_choose_it():
    staff = make_user("trener@test.local", is_trainer=True)
    make_user("ivan@test.local")
    with db.session_scope() as s:
        s.add(GymCard(position=1, title="Grupa", plans="grupni"))
        s.add(GymCard(position=2, title="Reformer", plans="", buys="reformer"))
        s.add(GymCard(position=3, title="Pilates za cure", plans=""))
        s.add(GymCard(position=4, title="Polu", plans="poluindividualni"))
    grupa, reformer, pilates, polu = db.gym_cards()
    assert [g.pay_plan for g in (grupa, reformer, pilates, polu)] == ["grupni", "reformer", "", ""]

    ivan = client_for("ivan@test.local")
    home = ivan.get("/").text
    assert 'href="/uplata/grupni" data-window=""' in home and 'href="/uplata/reformer" data-window=""' in home
    assert 'id="winDlg"' in home and 'class="ed-buys"' not in home
    # no window: the contact, for a member too (its card on Cjenik until
    # 1.12.2026, when Cjenik stopped selling anything)
    polu_card = home[home.index("Polu</span></h3>"):]
    assert 'href="#kontakt"' in polu_card[:polu_card.index("</a>")] and "/cjenik#" not in home
    visitor = TestClient(app).get("/").text
    assert 'data-next="/?plan=reformer" data-for="Reformer"' in visitor

    url = f"/dvorana/{pilates.id}/gumb"
    for who, code in ((TestClient(app), 401), (ivan, 403)):
        assert who.post(url, data={"plan": "reformer"}).status_code == code
    c = client_for("trener@test.local")
    assert c.get("/").text.count('class="ed-buys"') == 2              # the two that stand for no plan
    assert c.post(url, data={"plan": "individualni"}).json() == {"ok": True}
    assert 'href="/uplata/individualni" data-window=""' in ivan.get("/").text
    for bad in ("poluindividualni", "online", "x"):
        assert c.post(url, data={"plan": bad}).status_code == 400
    assert c.post("/dvorana/999999/gumb", data={"plan": ""}).status_code == 404
    with db.session_scope() as s:
        g = s.get(GymCard, pilates.id)
        assert (g.buys, g.updated_by) == ("individualni", staff)
    assert c.post(url, data={"plan": ""}).status_code == 200
    assert 'href="/uplata/individualni"' not in ivan.get("/").text


def test_moja_clanarina_s_buttons_open_the_windows():
    """(Cjenik's opened them too until 1.12.2026: it sells nothing,
    tests/test_cjenik.py.)"""
    uid = make_user("ivan@test.local")
    set_details(make_user("trener@test.local", is_trainer=True))
    c = client_for("ivan@test.local")
    db.record_payment(uid, "reformer", slots=3)
    db.record_payment(uid, "grupni", sessions_per_cycle=8)
    html = unescape(c.get("/moja-clanarina").text)
    assert "Dokupi termine →" in html and "Podaci za uplatu →" in html
    # nothing that is paid to the account, or online, sends anyone to the gym
    assert "Uplatu obavi u dvorani" not in html and "— u dvorani." not in html
    assert html.count("data-window") >= 2 and 'id="winDlg"' in html
    assert 'href="/uplata/reformer"' in html and 'href="/uplata/grupni"' in html


# ---------- an online tier's confirmation (/pretplata/<tier>) ----------

def test_the_confirmation_shows_the_tier_its_price_and_its_period(monkeypatch):
    make_user("ivan@test.local")
    slots = copy.SLOTS
    key = web.ONLINE_TIER_SLOTS
    assert set(key) == {"start", "pro", "elite"} and all(f"{k}.title" in slots for k in key.values())
    db.set_copy("price.online.amount", "25", None)
    db.set_copy(f"{key['start']}.year_price", "15 €", None)
    c = client_for("ivan@test.local")
    monkeypatch.setattr(config, "today", lambda: date(2027, 1, 31))
    r = c.get("/pretplata/start?razdoblje=month")
    html = unescape(r.text)
    assert r.headers["cache-control"] == "private, no-store"
    assert "Potvrdi pretplatu" in html and "Bez online plana" in html and "25 €" in re.sub(r"<[^>]+>", "", html)
    assert "<dd>31.1.2027.</dd>" in html and "<dd>28.2.2027.</dd>" in html
    assert 'name="razdoblje" value="month"' in html and "svaki mjesec" in html
    html = unescape(c.get("/pretplata/start").text)                  # the landing's cards open on the year
    assert "<dd>31.1.2028.</dd>" in html and "svake godine" in html and 'value="year"' in html
    monkeypatch.setattr(config, "today", lambda: date(2028, 2, 29))
    assert "<dd>28.2.2029.</dd>" in c.get("/pretplata/start?razdoblje=year").text
    assert 'href="/ugovor-o-pretplati" target="_blank"' in html and 'href="/uvjeti-koristenja" target="_blank"' in html
    assert c.get("/pretplata/grupni").status_code == 404
    # a visitor logs in first
    r = TestClient(app).get("/pretplata/pro", follow_redirects=False)
    assert r.status_code == 303 and unquote(r.headers["location"]) == "/login?next=/pretplata/pro"


def test_a_tier_with_no_price_has_nothing_to_pay():
    """"na upit": the contact, no form."""
    make_user("ivan@test.local")
    db.set_copy(f"{web.ONLINE_TIER_SLOTS['elite']}.price", "na upit", None)
    c = client_for("ivan@test.local")
    html = unescape(c.get("/pretplata/elite?razdoblje=month").text)
    assert "Cijenu ovog plana dogovori s trenerom." in html and 'class="sub-form"' not in html
    assert f'href="tel:{config.STUDIO_PHONE.replace(" ", "")}"' in html


def test_the_tier_he_has_is_not_sold_to_him_again():
    uid = make_user("ivan@test.local")
    db.record_payment(uid, "online", tier="pro")
    db.set_copy("price.online.amount", "25", None)
    db.set_copy(f"{web.ONLINE_TIER_SLOTS['pro']}.price", "30 €", None)
    c = client_for("ivan@test.local")
    html = unescape(c.get("/pretplata/pro?razdoblje=month").text)
    assert "Ovo je već tvoj plan." in html and 'class="sub-form"' not in html
    html = unescape(c.get("/pretplata/start?razdoblje=month").text)
    now = re.search(r'(?s)<div class="sub-side">(.*?)</div>', html).group(1)
    assert copy.online_tier_names(db.copy_texts())["pro"] in now and 'class="sub-form"' in html
    # "Vrijedi do" is the paid period's end since 15.12.2026 (Kraj; dospijeće, a week later, until then)
    held = {m.plan: m for m in db.memberships_for(uid)}["online"]
    assert f'Vrijedi do</span> {held.next_payment:%-d.%-m.%Y.}' in now and f"{held.dospijece:%-d.%-m.%Y.}" not in now


def test_nothing_is_paid_before_stripe_and_never_without_both_boxes(monkeypatch):
    """Both boxes are asked by the server too. While online payments are off
    nothing is charged and nothing kept; on, the way is the checkout."""
    make_user("ivan@test.local")
    db.set_copy("price.online.amount", "25", None)
    c = client_for("ivan@test.local")
    started: list[tuple] = []
    monkeypatch.setattr(web, "placanje", lambda request, plan, sessions=None, tier=None:
                        started.append((plan, sessions, tier)) or web.RedirectResponse("/kod-stripea", status_code=303))
    both = {"razdoblje": "month", "uvjeti": "1", "odmah": "1"}

    assert payments.sellable_plans() == {} or "online" not in payments.sellable_plans()
    r = c.post("/pretplata/start", data=both, follow_redirects=False)
    assert r.status_code == 200
    assert re.search(r'class="pay-after sub-soon" role="status">', r.text) and "Online plaćanje stiže uskoro" in r.text
    assert started == [] and db.memberships_for(db.get_user_by_email("ivan@test.local").id) == []

    for missing in ({"uvjeti": ""}, {"odmah": ""}, {"uvjeti": "0"}, {"uvjeti": "", "odmah": ""}):
        r = c.post("/pretplata/start", data={**both, **missing}, follow_redirects=False)
        assert r.status_code == 303 and "obje kvačice" in unquote(r.headers["location"])
        assert "razdoblje=month" in r.headers["location"]
    assert c.post("/pretplata/x", data=both, follow_redirects=False).status_code == 404
    assert TestClient(app).post("/pretplata/start", data=both, follow_redirects=False).headers["location"] == "/login"

    monkeypatch.setattr(payments, "sellable_plans", lambda: {"online": "price_x"})
    r = c.post("/pretplata/start", data=both, follow_redirects=False)
    assert r.headers["location"] == "/kod-stripea" and started == [("online", None, "start")]
    c.post("/pretplata/start", data={**both, "odmah": ""})
    assert len(started) == 1


def test_staff_acting_as_a_member_confirm_nothing_for_him(monkeypatch):
    make_user("trener@test.local", is_trainer=True)
    uid = make_user("ivan@test.local")
    monkeypatch.setattr(payments, "sellable_plans", lambda: {"online": "price_x"})
    started: list = []
    monkeypatch.setattr(web, "placanje", lambda *a, **k: started.append(a) or web.RedirectResponse("/x", 303))
    c = client_for("trener@test.local")
    assert c.post(f"/kao/{uid}", follow_redirects=False).status_code == 303
    r = c.post(f"/pretplata/start?kao={uid}", data={"uvjeti": "1", "odmah": "1", "kao": str(uid)},
               follow_redirects=False)
    assert started == [] and r.status_code in (303, 409)


def test_the_three_legal_pages_are_everyone_s_and_editable_in_place():
    """Since 6.12.2026 (the owner: "can you create something yourself in that
    style and change what is needed and put it there on the page?") each
    holds its text, Amir's articles as the app works, for a visitor too, and
    staff edit it in place; the privacy notice is the third. A member reads
    its slash forms as his sex; the app's rules it states are config's."""
    make_user("trener@test.local", is_trainer=True)
    visitor, staff = TestClient(app), client_for("trener@test.local")
    for path, doc, title, first in (
            ("/uvjeti-koristenja", "pravno.uvjeti", "Uvjeti korištenja", "OPĆI UVJETI POSLOVANJA I PRAVILA KORIŠTENJA DVORANE"),
            ("/ugovor-o-pretplati", "pravno.ugovor", "Ugovor o pretplati", "UGOVOR O PRETPLATI NA ONLINE PROGRAME QMOVE"),
            ("/privatnost", "pravno.privatnost", "Zaštita osobnih podataka", "OBAVIJEST O ZAŠTITI OSOBNIH PODATAKA")):
        html = unescape(visitor.get(path).text)
        assert f"{title}</span></h1>" in html and first in html and "u pripremi" not in html, path
        assert "QUALITY MOVEMENT TRAINING d.o.o." in html and config.STUDIO_EMAIL in html
        assert f'data-copy="{doc}.text"' in staff.get(path).text
        assert copy.SLOTS[f"{doc}.text"].max == copy.CAP_LEGAL >= 40_000 > len(copy.SLOTS[f"{doc}.text"].default)
    terms = copy.SLOTS["pravno.uvjeti.text"].default
    assert f"najkasnije {config.CANCEL_CUTOFF_HOURS} sata prije početka" in terms
    assert f"{config.BOOKING_WEEKS} tjedna unaprijed" in terms and f"još {Membership.GRACE_DAYS} dana" in terms
    assert "IBAN" not in terms and "HR12" not in terms and "OIB" not in terms             # no account, no OIB on a page
    make_user("ana@test.local")
    db.update_profile(db.get_user_by_email("ana@test.local").id, "Ana", "Horvat", date(1990, 1, 1), "", sex="f")
    read = unescape(client_for("ana@test.local").get("/uvjeti-koristenja").text)
    assert "pročitala i razumjela" in read and "pročitao/la" not in read


def test_the_sign_up_the_landing_and_the_consent_link_the_legal_pages(monkeypatch):
    """What opening an account accepts is said under its button, on the
    page and in the window, the two pages opening in a new tab (the form
    keeps what was typed); the landing's foot links both; the
    questionnaire's health consent links the privacy notice, outside its
    label (a tap on the link never ticks the box)."""
    monkeypatch.setattr(config, "signup_mode", lambda: "open")
    guest = TestClient(app)
    terms = 'href="/uvjeti-koristenja" target="_blank" rel="noopener"'
    privacy = 'href="/privatnost" target="_blank" rel="noopener"'
    for path in ("/signup", "/"):
        html = unescape(guest.get(path).text)
        assert terms in html and privacy in html, path
        assert "Otvaranjem računa prihvaćaš" in html and "Obavijesti o zaštiti osobnih podataka" in html, path
    foot = unescape(guest.get("/").text).split("<footer>", 1)[1]
    assert 'href="/uvjeti-koristenja"' in foot and 'href="/privatnost"' in foot
    ivan = make_user("ivan@test.local")
    db.update_profile(ivan, "Ivan", "Čović", date(1990, 1, 1), "", sex="m")
    db.record_payment(ivan, "grupni")                                           # a gym plan fills it
    upitnik = unescape(client_for("ivan@test.local").get("/upitnik").text)
    consent = upitnik.split('class="q-consent"', 1)[1]
    assert privacy in consent and consent.index("</label>") < consent.index(privacy)


# ---------- the login window ----------

def test_the_login_asks_whom_to_write_to_while_registration_is_closed(monkeypatch):
    phone = config.STUDIO_PHONE.replace(" ", "")
    monkeypatch.setenv("SIGNUP_MODE", "")
    monkeypatch.setattr(config, "signup_mode", lambda: "closed")
    c = TestClient(app)
    for path in ("/", "/login"):
        html = unescape(c.get(path).text)
        assert "Nemaš račun? Javi nam se:" in html and f'href="tel:{phone}"' in html, path
        assert 'href="/signup"' not in html
    # nothing of Google's here until 7.12.2026 (the owner's "later"); since then
    # "Nastavi s Googleom" is built and dormant without its two keys, which the
    # suite blanks: no button and no way to it (tests/test_google.py has the rest)
    login = c.get("/login").text
    assert 'class="g-btn"' not in login and "/prijava/google" not in login and "accounts.google" not in login
    monkeypatch.setattr(config, "signup_mode", lambda: "open")
    assert "Nemaš račun? Javi nam se:" not in unescape(c.get("/login").text)


def test_a_wrong_password_keeps_the_way_back_to_the_plan():
    make_user("ivan@test.local")
    c = TestClient(app)
    r = c.post("/login", data={"email": "ivan@test.local", "password": "kriva", "next": "/?plan=reformer"},
               follow_redirects=False)
    html = c.get(r.headers["location"]).text
    assert 'name="next" value="/?plan=reformer"' in html
    r = c.post("/login", data={"email": "ivan@test.local", "password": "lozinka123", "next": "/?plan=reformer"},
               follow_redirects=False)
    assert r.headers["location"] == "/?plan=reformer"


# ---------- the reminder's way in ----------

def test_a_reminder_of_a_plan_paid_to_the_account_leads_to_its_window(mails):
    for plan in ("grupni", "poluindividualni"):
        mailer.send_membership_reminder("ivan@test.local", plan, date(2027, 1, 5), plan=plan,
                                        next_payment=date(2027, 1, 5))
    grupni, polu = (html for _, _, html in mails)
    assert "/uplata/grupni" in grupni and "Podaci za uplatu" in grupni and "Uplata na račun" in grupni
    assert "/uplata/" not in polu and "/moja-clanarina" in polu
    assert not any(IBAN in h or "u dvorani" in h for h in (grupni, polu))


# ---------- the migration ----------

def _migration(name: str):
    path = pathlib.Path(__file__).resolve().parent.parent / "alembic" / "versions" / name
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_migration_leaves_the_account_empty_and_finds_the_cards_by_their_names():
    """Production's four cards, and some that must stay the contact."""
    migration = _migration("f1c6d8e2b074_payment_details.py")
    titles = [("Grupa", "grupni"), ("Individualni ", ""), ("rehabilitacija", ""), ("REFORMER", ""),
              ("Pilates za cure", ""), ("Reformer", "reformer"), ("Novi reformer", "")]
    with db.session_scope() as s:
        for i, (title, plans) in enumerate(titles, 1):
            s.add(GymCard(position=i, title=title, plans=plans))
    with db.engine.connect() as conn:
        with conn.begin() as tx:
            with Operations.context(MigrationContext.configure(conn)):
                migration.downgrade()
                assert conn.execute(sa_text("SELECT to_regclass('payment_details')")).scalar() is None
                migration.upgrade()
            buys = conn.execute(sa_text("SELECT buys FROM gym_cards ORDER BY position")).scalars().all()
            assert buys == ["", "individualni", "rehabilitacija", "reformer", "", "", ""]
            row = conn.execute(sa_text("SELECT * FROM payment_details")).mappings().one()
            assert (row["id"], row["recipient"], row["iban"], row["street"], row["place"]) == (1, "", "", "", "")
            assert row["phone"] == config.STUDIO_PHONE and row["updated_by"] is None
            table = PaymentDetails(prices=row["prices"]).price_table
            assert tuple(table) == PRICE_KEYS
            assert [int(p) for p, _ in table.values()] == [60, 70, 80, 35, 35, 40]
            assert all(p == b for p, b in table.values())
            with pytest.raises(Exception, match="ck_payment_details_one"), conn.begin_nested():
                conn.execute(sa_text("INSERT INTO payment_details (id) VALUES (2)"))
            tx.rollback()


# ---------- in the browser ----------

@pytest.fixture(scope="module")
def server():
    import uvicorn
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning", lifespan="off"))
    th = threading.Thread(target=srv.run, daemon=True); th.start()
    for _ in range(100):
        try:
            if httpx.get(f"http://127.0.0.1:{PORT}/healthz", timeout=1).status_code == 200:
                break
        except Exception:
            time.sleep(0.1)
    yield f"http://127.0.0.1:{PORT}"
    srv.should_exit = True; th.join(timeout=5)


def still(page, selector: str) -> None:
    """Bring the first `selector` to the middle of the screen, as a member
    does before he presses it (down the page, and along the swipe row its
    card is in), and wait until nothing moves and it is what a finger there
    would touch: in WebKit a tap on something still scrolling only stops it."""
    page.evaluate("s => document.querySelector(s).scrollIntoView({block: 'center', inline: 'center', "
                  "behavior: 'instant'})", selector)
    page.wait_for_function("""s => new Promise(done => {
      const at = () => { const r = document.querySelector(s).getBoundingClientRect(); return [r.x, r.y].join(); };
      const was = at();
      setTimeout(() => {
        const el = document.querySelector(s), r = el.getBoundingClientRect();
        const hit = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
        done(at() === was && !!hit && (el.contains(hit) || hit.contains(el)));
      }, 400);
    })""", arg=selector)


def phone(p, server: str, email: str | None = None, width: int = 390, **kw):
    """A phone's page, logged in as `email` or a visitor, and its script
    errors. service_workers="block": the page's own requests reach a route
    (in WebKit the service worker would hide them), and no page comes from
    its cache."""
    browser = p.chromium.launch()
    ctx = browser.new_context(viewport={"width": width, "height": 800}, has_touch=True, is_mobile=True,
                              service_workers="block", **kw)
    if email:
        ctx.add_cookies([{"name": "session", "value": client_for(email).cookies.get("session"), "url": server}])
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    return browser, ctx, page, errors


def cards() -> None:
    with db.session_scope() as s:
        s.add(GymCard(position=1, title="Grupa", plans="grupni"))
        s.add(GymCard(position=2, title="REFORMER", plans="", buys="reformer"))


SEEN = """() => {
  const q = s => document.querySelector('#winBody ' + s), t = s => (q(s) || {}).textContent;
  const raw = [...document.querySelectorAll('#winBody .pay-v')].map(x => x.getAttribute('data-raw'));
  const img = q('.pay-code img'), box = document.getElementById('winDlg').getBoundingClientRect();
  return {total: t('[data-f="total"]'), sum: t('[data-f="sum"]'), raw: raw, shown: t('[data-f="amount"]'),
          src: img && img.getAttribute('src'), save: q('.pay-save') && q('.pay-save').getAttribute('href'),
          loading: !!q('.pay.is-loading'), copy: [...document.querySelectorAll('#winBody .pay-copy')].map(b => b.disabled),
          wide: document.documentElement.scrollWidth - innerWidth,
          fits: box.left >= 0 && box.right <= innerWidth && box.top >= 0 && box.bottom <= innerHeight,
          inner: document.getElementById('winBody').scrollWidth - document.getElementById('winBody').clientWidth};
}"""


@pytest.mark.parametrize("width", [390, 360])
def test_phone_a_visitor_signs_in_from_a_plan_and_its_window_opens_by_itself(server, width):
    """"If a visitor who is not logged in presses the same button, he should
    be redirected to sign in": in a window, which says what he goes on to;
    after the login the plan's payment opens, once. A link without a plan
    leaves him on the page he was on."""
    pw = pytest.importorskip("playwright.sync_api")
    uid = make_user("ivan@test.local")
    set_details(make_user("trener@test.local", is_trainer=True))
    cards()
    with pw.sync_playwright() as p:
        browser, _, page, errors = phone(p, server, width=width)
        page.goto(server + "/", wait_until="load")
        # scrolled down to the card, as everyone who presses it is: the
        # window is on the screen and the page stays where it was
        # (at once: a tap while the page still scrolls only stops it)
        still(page, 'a[data-next="/?plan=reformer"]')
        at = page.evaluate("scrollY")
        assert at > 300
        page.locator('a[data-next="/?plan=reformer"]').first.tap()
        page.wait_for_selector("#authDlg[open]")
        page.wait_for_timeout(500)
        assert abs(page.evaluate("scrollY") - at) < 60
        assert page.evaluate("getComputedStyle(document.getElementById('authDlg')).position") == "fixed"
        assert page.locator("#authDlg .auth-for").inner_text().strip() == "Nastavljaš na: Reformer"
        assert page.locator('#authDlg input[name="next"]').input_value() == "/?plan=reformer"
        box = page.locator("#authDlg").bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= width
        assert box["y"] >= 0 and box["y"] + box["height"] <= 800
        assert page.evaluate("document.documentElement.scrollWidth - innerWidth") <= 0
        # another way in, with no plan: back to where he is, and nothing said
        page.keyboard.press("Escape")
        page.evaluate("qmtAuthOpen('login')")
        assert page.locator('#authDlg input[name="next"]').input_value() == "/"
        assert page.locator("#authDlg .auth-for").is_hidden()
        page.keyboard.press("Escape")
        page.locator('a[data-next="/?plan=reformer"]').first.tap()
        page.fill('#authDlg input[name="email"]', "ivan@test.local")
        page.fill('#authDlg input[name="password"]', "lozinka123")
        page.locator("#authDlg .auth-go").tap()
        page.wait_for_selector("#winDlg[open] .pay-total")
        assert page.url.rstrip("/") == server                         # ?plan= is gone
        seen = page.evaluate(SEEN)
        assert seen["total"] == "40" and seen["raw"][3] == f"{uid}-5-1"
        assert seen["wide"] <= 0 and seen["inner"] <= 0 and seen["fits"], seen
        page.reload(wait_until="load")
        page.wait_for_timeout(400)
        assert page.locator("#winDlg[open]").count() == 0
        assert errors == []
        browser.close()


@pytest.mark.parametrize("width", [390, 360])
def test_phone_odjava_lands_on_the_login_window_and_the_email_is_the_account_s_name(server, width):
    """(5.12.2026, the owner) "when I press "odjava" I would like the app to
    land on the same page as when I press "prijava"": the front page, its
    login window open, the address without ?prijava (a reload opens none);
    and the email is the account's name for the password manager
    (autocomplete="username": as "email" Chrome offered addresses there)."""
    pw = pytest.importorskip("playwright.sync_api")
    make_user("ivan@test.local")
    with pw.sync_playwright() as p:
        browser, _, page, errors = phone(p, server, "ivan@test.local", width=width)
        page.goto(server + "/raspored", wait_until="load")
        page.evaluate("document.querySelector('form[action=\"/logout\"]').requestSubmit()")
        page.wait_for_selector("#authDlg[open]")
        assert page.url == server + "/"
        assert page.locator("#authDlg #al-email").get_attribute("autocomplete") == "username"
        assert page.locator("#authDlg #al-pass").get_attribute("autocomplete") == "current-password"
        assert page.evaluate("document.activeElement.id") == "al-email"
        box = page.locator("#authDlg").bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= width
        page.reload(wait_until="load")
        page.wait_for_timeout(300)
        assert page.locator("#authDlg[open]").count() == 0
        assert errors == []
        browser.close()


def test_phone_the_window_s_amounts_follow_the_number_and_are_copied(server):
    """"a user can select a number of slots he wants to book and the
    payement details will update for him": every value shown, copied and
    scanned is the chosen number's, and nothing can be copied while the
    new ones are on their way."""
    pw = pytest.importorskip("playwright.sync_api")
    uid = make_user("ivan@test.local")
    set_details(make_user("trener@test.local", is_trainer=True))
    cards()
    with pw.sync_playwright() as p:
        browser, _, page, errors = phone(p, server, "ivan@test.local")
        page.add_init_script("window.copied = []; Object.defineProperty(navigator, 'clipboard', {configurable: true, "
                             "value: {writeText: t => { window.copied.push(t); return Promise.resolve(); }}});")
        page.goto(server + "/", wait_until="load")
        still(page, 'a[data-window][href="/uplata/reformer"]')
        page.locator('a[data-window][href="/uplata/reformer"]').first.tap()
        page.wait_for_selector("#winDlg[open] .pay-total")
        assert page.url.rstrip("/") == server                         # a window, no page
        assert page.evaluate("document.activeElement.id") == "payTitle"
        plus = page.locator('#winBody [data-step="1"]')
        for _ in range(3):
            plus.tap()
        page.wait_for_function("document.querySelector('#winBody [data-f=total]').textContent === '160'")
        seen = page.evaluate(SEEN)
        assert (seen["sum"], seen["shown"]) == ("4 × 40 €", "160,00 €")
        assert seen["raw"] == ["Primjer obrt", IBAN, "160,00", f"{uid}-5-4", "Reformer 4 termina"]
        assert seen["src"] == "/uplata/reformer/kod.png?n=4" and seen["save"] == "/uplata/reformer/kod.png?spremi=1&n=4"
        assert not seen["loading"] and not any(seen["copy"])
        page.wait_for_function("(i => i.complete && i.naturalWidth > 400)(document.querySelector('#winBody .pay-code img'))")
        for b in page.locator("#winBody .pay-copy").all():
            b.tap()
        page.wait_for_function("window.copied.length === 5")
        assert page.evaluate("window.copied") == seen["raw"]
        assert page.locator("#winBody .pay-copy.is-done").first.inner_text() == "Kopirano"

        # a slow answer for an earlier number never overwrites the newer one's
        held: list = []
        page.route("**/uplata/reformer/podaci?n=10", lambda route: held.append(route))
        page.locator('#winBody [data-n="10"]').tap()
        page.wait_for_function("() => document.querySelector('#winBody .pay').classList.contains('is-loading')")
        for _ in range(100):
            if held:
                break
            page.wait_for_timeout(50)
        assert held and all(page.evaluate(SEEN)["copy"])              # nothing to copy meanwhile
        page.locator('#winBody [data-n="5"]').tap()
        page.wait_for_function("document.querySelector('#winBody [data-f=total]').textContent === '200'")
        held[0].continue_()
        page.wait_for_timeout(500)
        seen = page.evaluate(SEEN)
        assert seen["total"] == "200" and seen["raw"][3] == f"{uid}-5-5" and not seen["loading"]

        # emptied, or past the most: dimmed, nothing to copy; right again after
        page.fill("#payN", "")
        assert all(page.evaluate(SEEN)["copy"])
        page.fill("#payN", str(SLOTS_MAX + 1))
        page.wait_for_timeout(400)
        assert all(page.evaluate(SEEN)["copy"]) and page.evaluate(SEEN)["total"] == "200"
        page.fill("#payN", "2")
        page.wait_for_function("document.querySelector('#winBody [data-f=total]').textContent === '80'")
        assert not any(page.evaluate(SEEN)["copy"])
        page.locator('#winBody [data-step="-1"]').tap()
        page.locator('#winBody [data-step="-1"]').tap()
        page.wait_for_function("document.querySelector('#winBody [data-f=total]').textContent === '40'")
        assert page.input_value("#payN") == "1"                       # never under one

        # the server fails: the old amounts stay dimmed, never copied
        page.route("**/uplata/reformer/podaci?n=3", lambda route: route.fulfill(status=500, body=""))
        page.fill("#payN", "3")
        page.wait_for_timeout(700)
        assert all(page.evaluate(SEEN)["copy"])

        # the group's window, another's after this one
        page.locator("#winDlg .fb-x button").tap()
        page.wait_for_selector("#winDlg", state="hidden")
        still(page, 'a[data-window][href="/uplata/grupni"]')
        page.locator('a[data-window][href="/uplata/grupni"]').first.tap()
        page.wait_for_selector("#winDlg[open] .pay-seg")
        page.locator('#winBody .pay-seg label:has(input[value="16"])').tap()
        page.wait_for_function("document.querySelector('#winBody [data-f=total]').textContent === '80'")
        assert page.evaluate(SEEN)["raw"][2:] == ["80,00", f"{uid}-1-16", "Grupni trening 16 treninga"]
        assert errors == []
        browser.close()


def test_phone_the_confirmation_waits_for_both_boxes_and_pays_nothing_yet(server):
    """"a popup window should appear like the one shape club has, not the
    redirection to the 'moja članarina' tab": for the period its cards
    show, its button closed until both boxes are ticked; until Stripe it
    says the payment is coming, and no request leaves."""
    pw = pytest.importorskip("playwright.sync_api")
    make_user("ivan@test.local")
    db.set_copy("price.online.amount", "25", None)
    db.set_copy(f"{web.ONLINE_TIER_SLOTS['start']}.year_price", "15 €", None)
    with pw.sync_playwright() as p:
        browser, _, page, errors = phone(p, server, "ivan@test.local")
        posts: list[str] = []
        page.on("request", lambda r: posts.append(r.url) if r.method == "POST" else None)
        page.goto(server + "/", wait_until="load")
        button = page.locator('a[data-window="period"][href="/pretplata/start"]').first
        period = page.locator('[data-period-group]:has(a[href="/pretplata/start"]) .period button[data-period="month"]')
        still(page, '[data-period-group]:has(a[href="/pretplata/start"]) .period')
        period.first.tap()
        still(page, 'a[data-window="period"][href="/pretplata/start"]')
        button.tap()
        page.wait_for_selector("#winDlg[open] .sub-form")
        assert page.url.rstrip("/").split("#")[0].rstrip("/") == server
        assert page.locator('#winBody input[name="razdoblje"]').input_value() == "month"
        go = page.locator("#winBody .sub-form [type=submit]")
        assert go.is_disabled()
        page.locator('#winBody input[name="uvjeti"]').tap()
        assert go.is_disabled()
        page.locator('#winBody input[name="odmah"]').tap()
        assert go.is_enabled() and page.locator("#winBody .sub-soon").is_hidden()
        go.tap()
        page.wait_for_selector("#winBody .sub-soon:not([hidden])")
        assert page.locator("#winDlg[open]").count() == 1 and posts == []
        page.locator('#winBody input[name="odmah"]').tap()
        assert go.is_disabled()
        page.locator("#winBody [data-close]").tap()
        assert page.locator("#winDlg[open]").count() == 0
        # the other period, the same card
        still(page, '[data-period-group]:has(a[href="/pretplata/start"]) .period')
        page.locator('[data-period-group]:has(a[href="/pretplata/start"]) .period button[data-period="year"]').first.tap()
        still(page, 'a[data-window="period"][href="/pretplata/start"]')
        button.tap()
        page.wait_for_selector("#winDlg[open] .sub-form")
        assert page.locator('#winBody input[name="razdoblje"]').input_value() == "year"
        assert errors == []
        browser.close()


def test_without_the_script_the_pages_add_up_and_confirm_by_themselves(server):
    pw = pytest.importorskip("playwright.sync_api")
    uid = make_user("ivan@test.local")
    set_details(make_user("trener@test.local", is_trainer=True))
    cards()
    db.set_copy("price.online.amount", "25", None)
    with pw.sync_playwright() as p:
        browser, _, page, _ = phone(p, server, "ivan@test.local", java_script_enabled=False)
        page.goto(server + "/", wait_until="load")
        assert page.locator('a[href="/uplata/reformer"]').count() == 1      # the card's button, a plain link
        page.goto(server + "/uplata/reformer", wait_until="load")
        page.fill('input[name="n"]', "6")
        page.locator(".pay-recount").click()
        page.wait_for_url("**/uplata/reformer?n=6")
        assert page.locator('[data-f="total"]').inner_text() == "240"
        assert page.locator('[data-f="reference"]').inner_text() == f"HR00 {uid}-5-6"
        assert page.locator(".pay-copy").first.is_hidden()
        page.goto(server + "/pretplata/start?razdoblje=month", wait_until="load")
        page.locator('input[name="uvjeti"]').check()
        page.locator('input[name="odmah"]').check()
        page.locator(".sub-form [type=submit]").click()
        page.wait_for_load_state("load")
        assert page.locator(".sub-soon").is_visible()
        browser.close()
