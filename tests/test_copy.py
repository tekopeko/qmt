"""In-place editable copy: src/qmt/copy.py (the slots and their caps),
POST /copy/{key} (the save), _copy.html (the macros), the editor in base.html,
the landing's announcements (rows since 18.10.2026: their fields edited
through virtual keys on the same routes, "+ Dodaj najavu" and "Obriši
najavu", the cap of eight, and the migration that made the two old sets of
slots rows; since 29.10.2026 their order, ↑ / ↓, and the migration that
deferred its constraint), their photos (POST /copy/{key}/slika, GET /slika/{name}), the
gym's cards (rows since 20.10.2026, the same way: virtual keys, "+ Dodaj
karticu" and "Obriši karticu", the cap of eight, their migration), the
reference prices (the price.<plan>.* and addon.* slots), the migration
that turned the offer cards' bullets into lists, and the opening hours'
rows (a RowsSlot since 20.10.2026: cells, rows removed and added, and the
migration that folded the six old slots in, with the QMove tiers' add-on
words, one slot each from the same day until the line went on 21.10.2026),
and an emptied text, which stays empty since 20.10.2026 but for a number,
the QMove tiers without a MojiMakrosi line (21.10.2026), and the extra
lines (20.10.2026: plain lines added with "+ Dodaj tekst" under every
card's bullets, in the contact block and under the headline, and the
migration that gave a gym card its own), and one number one slot on both
pages (21.10.2026: /moja-clanarina's "Dodaj plan" cards print the landing's
prices, a gym plan's yearly price is a slot of its own, and the migration
that made each card one text and carried the gym cards' typed yearly
prices), and the guide through the training (29.10.2026: its slots, an
emptied one, /vodic; its place on /upitnik is tests/test_upitnik.py's), and
the karton's texts (25.11.2026: every static text of /karton a slot, its
words as the page printed them, a control's required, an emptied one
nothing for a member, every view printing its own, the editor's panel "Svi
tekstovi kartona", and in a browser on a phone a heading, a button's words,
a <summary>'s, a link's and a panel row edited in place without pressing
what holds them; the long-text walk covers its three views, every form
open; its order and columns are tests/test_karton.py's), and every other
member-facing text (25.11.2026: the raspored, the online pages, the player,
the profile, the login pages and window, base.html's own pieces, the rest
of the landing, /moja-clanarina and /prehrana a slot each, their defaults
the pages' words, required as the karton's, an emptied optional one no
element, an edit shown to every viewer; /tekstovi, every plain text on one
page, its search in a browser; in a browser on a phone a heading, a link's
words and the player's Spremi edited in place without pressing them; the
long-text walk covers every member page, its dialogs and bars. The static
rule is tests/test_copy_rule.py's).

The browser half is the net under the texts. Their design limits were lifted
on 16.10.2026 (src/qmt/copy.py): it starts the app in a thread, fills every
slot with a long text — once with words, once with one unbreakable word (the
guide's in three lines) — gives the first announcement's text three lines
and a photo behind it, and measures the pages at four widths (the guide's
two among them: /upitnik opens on it, and /vodic).
Nothing may overflow or be cut, and the cards' prices stay level. It proves
no design; that pass comes once the copy is final. On the way it walks the
landing's rows of cards, the announcements' among them (one card per view;
they move on by themselves, on a phone and on a desktop, and hold still when
they must), the editor's switch and photo pills, adding and deleting a card, the
gym's cards added, hidden and deleted, the opening hours' rows removed, added
and emptied, a text emptied and brought back with Zadano, and the install
banner's week between asks.
Beside the walk, on the same server: the editor's ↑ / ↓ with the gym
owner's five announcements (29.10.2026), and /clanarine's add form, whose
script shows the tier select that fits the chosen plan (the online plan's
QMove tiers are the landing cards' titles; the rest is in
tests/test_clanarina.py).
"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import pathlib
import re
import threading
import time
from datetime import date, datetime, timedelta
from decimal import Decimal
from html import unescape

os.environ["DATABASE_URL"] = "postgresql+psycopg:///qmt_test"
os.environ["ALLOWED_EMAILS"] = "ivan@test.local"
os.environ["OWNER_EMAIL"] = "trener@test.local"

import httpx
import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import inspect as sa_inspect, text as sa_text
from sqlalchemy.exc import IntegrityError

from qmt import auth, config, copy, db, storage
from qmt.models import PLAN_TYPES, Base, Booking, SiteCopy, TrainingLog, User
from qmt.web.app import app

# every page that has editable text and staff open (25.11.2026: the raspored, the
# online list, the profile; /tekstovi lists every plain text; since 27.11.2026
# the tab Dvoranski treninzi; since 30.11.2026 the payment window, an online
# tier's confirmation, the two legal texts. The online pages that need a programme, the
# player and the login pages are walked on their own)
PAGES = ("/", "/moja-clanarina", "/cjenik", "/prehrana", "/upitnik", "/vodic", "/karton", "/dvoranski", "/raspored", "/treninzi",
         "/profil", "/tekstovi", "/uplata/reformer", "/pretplata/start", "/uvjeti-koristenja", "/ugovor-o-pretplati",
         "/privatnost")


@pytest.fixture(autouse=True)
def clean_db(tmp_path, monkeypatch):
    Base.metadata.drop_all(db.engine)
    Base.metadata.create_all(db.engine)
    # Photos land in a throwaway dir, never the real data/uploads, and never
    # the real R2 bucket: a developer's .env may carry live R2_* keys (as in
    # tests/test_programs.py). The browser test's server is a thread of this
    # process, and storage reads config at every call: it sees these too.
    monkeypatch.setattr(config, "MEDIA_DIR", tmp_path / "uploads")
    monkeypatch.setattr(config, "R2_ACCOUNT_ID", "")
    yield


def make_user(email: str, is_trainer: bool = False, plans: tuple[str, ...] = ()) -> int:
    u = db.create_user(email, email.split("@")[0], auth.hash_password("lozinka123"))
    db.mark_email_verified(email)
    db.update_profile(u.id, email.split("@")[0], "Test", date(1990, 1, 1), "")
    if is_trainer:
        with db.session_scope() as s:
            s.get(User, u.id).is_trainer = True
    for plan in plans:
        db.record_payment(u.id, plan)
    return u.id


def client_for(email: str) -> TestClient:
    c = TestClient(app)
    r = c.post("/login", data={"email": email, "password": "lozinka123"}, follow_redirects=False)
    assert r.status_code == 303, "login failed"
    return c


# ---------- the route ----------

def test_only_a_trainer_saves_and_the_limit_and_reset_hold():
    make_user("ivan@test.local"); make_user("trener@test.local", is_trainer=True)
    key, slot = "hero.kicker", copy.SLOTS["hero.kicker"]

    assert TestClient(app).post(f"/copy/{key}", data={"text": "x"}).status_code == 401
    assert client_for("ivan@test.local").post(f"/copy/{key}", data={"text": "x"}).status_code == 403

    t = client_for("trener@test.local")
    r = t.post(f"/copy/{key}", data={"text": "  Novi   uvodni\n tekst.  "})   # spaces collapse, the line break stays
    assert r.status_code == 200 and r.json() == {"ok": True, "text": "Novi uvodni\ntekst.", "default": False}
    page = TestClient(app).get("/").text                                    # everyone reads the edit, in a .t span
    assert '<span class="t">Novi uvodni\ntekst.</span>' in page             # (span.t prints the line break)
    assert 'data-copy="hero.kicker"' not in page                            # ...without editor markup
    assert (f'<span class="ed t" data-copy="{key}" data-max="2000" data-label="{slot.label}">'
            "Novi uvodni\ntekst.</span>") in t.get("/").text                 # the editor has it
    r = t.post(f"/copy/{key}", data={"text": " a \n\n\n\n b "})              # one empty line at most
    assert r.json()["text"] == "a\n\nb" and db.copy_texts()[key] == "a\n\nb"

    r = t.post(f"/copy/{key}", data={"text": "x" * 2001})                   # the cap: against a stray paste
    assert r.status_code == 400 and r.json()["error"] == "Najviše 2000 znakova — ovo ih ima 2001."
    assert t.post(f"/copy/{key}", data={"text": "x" * 2000}).status_code == 200
    assert t.post("/copy/no.such.slot", data={"text": "x"}).status_code == 404

    for blank in ("   ", " \n \n\n "):                                       # emptied, it stays empty (20.10.2026):
        t.post(f"/copy/{key}", data={"text": "Nešto."})                     # line breaks alone are empty too
        r = t.post(f"/copy/{key}", data={"text": blank})
        assert r.json() == {"ok": True, "text": "", "default": False} and db.copy_texts() == {key: ""}
    page = TestClient(app).get("/").text                                    # a visitor gets nothing in its pill
    assert '<span class="kicker"></span>' in page and slot.default not in page

    t.post(f"/copy/{key}", data={"text": "Opet novi."})                     # reset=1 (Zadano): the default, no row
    r = t.post(f"/copy/{key}", data={"text": "ignoriran", "reset": "1"})
    assert r.json() == {"ok": True, "text": slot.default, "default": True} and db.copy_texts() == {}


def test_a_list_slot_takes_edits_additions_and_removals_within_its_limits():
    make_user("ivan@test.local"); make_user("trener@test.local", is_trainer=True)
    key, slot = "offer.online.points", copy.SLOTS["offer.online.points"]
    d = list(slot.default)

    assert TestClient(app).post(f"/copy/{key}", data={"text": "x", "index": "0"}).status_code == 401
    assert client_for("ivan@test.local").post(f"/copy/{key}", data={"text": "x", "index": "0"}).status_code == 403

    t = client_for("trener@test.local")
    def post(**data):
        return t.post(f"/copy/{key}", data=data)

    r = post(text="  Grupe   do 8 ", index="1")                             # edit one item
    assert r.status_code == 200 and r.json() == {"ok": True, "items": [d[0], "Grupe do 8", d[2]], "default": False}
    r = post(text="Četvrta stavka", index="3")                              # index == count appends
    assert r.json()["items"] == [d[0], "Grupe do 8", d[2], "Četvrta stavka"]
    assert json.loads(db.copy_texts()[key]) == r.json()["items"]            # one row, a JSON array
    page = TestClient(app).get("/").text                                    # everyone reads it...
    assert "Četvrta stavka" in page and f'data-copy="{key}"' not in page and 'class="ed-x"' not in page
    page = t.get("/").text                                                  # ...the editor gets a span per item
    assert page.count(f'data-copy="{key}"') == 4 and 'data-index="3"' in page

    r = post(text="", index="0")                                            # empty text removes the item
    assert r.json() == {"ok": True, "items": ["Grupe do 8", d[2], "Četvrta stavka"], "default": False}
    assert post(text="").json()["items"] == ["Grupe do 8", d[2], "Četvrta stavka"]    # no index: nothing to remove
    assert post(text="  ", index="3").json()["items"] == ["Grupe do 8", d[2], "Četvrta stavka"]  # nothing at n
    assert post(text="x").status_code == 400                                # a text needs an index
    assert post(text="x", index="9").status_code == 400                     # past the end
    assert post(text="x", index="-1").status_code == 400
    assert post(text="x", index="dva").status_code == 400

    for n in range(3, 12):                                                  # up to twelve...
        assert post(text=f"Stavka {n}", index=str(n)).status_code == 200
    r = post(text="Trinaesta", index="12")                                  # ...and not one more
    assert r.status_code == 400 and r.json()["error"] == "Najviše 12 stavki."
    r = post(text="x" * 2001, index="0")
    assert r.status_code == 400 and r.json()["error"] == "Najviše 2000 znakova — ovo ih ima 2001."
    assert post(text="x" * 2000, index="0").status_code == 200
    assert len(json.loads(db.copy_texts()[key])) == 12
    r = post(text=" Prvi red \n\n\n drugi red ", index="1")                # an item keeps its line breaks too
    assert r.json()["items"][1] == "Prvi red\n\ndrugi red"
    assert '<li><span class="t">Prvi red\n\ndrugi red</span></li>' in TestClient(app).get("/").text

    r = post(text="ignoriran", reset="1")                                   # Zadano: the whole default list
    assert r.json() == {"ok": True, "items": d, "default": True} and key not in db.copy_texts()

    for _ in d:                                                             # an emptied list stays empty...
        post(text="", index="0")
    assert json.loads(db.copy_texts()[key]) == []
    start = TestClient(app).get("/").text.split('id="usluge"')[1].split('class="card offer')[1]   # QMove START's card:
    assert d[1] not in start and d[2] not in start and "<ul>" not in start  # a visitor sees no bullets
    assert "Treniraj gdje god jesi." in start
    assert 'data-list="offer.online.points"' in t.get("/").text             # the editor can still add one


# ---------- the opening hours: a rows slot ----------

HOURS = "info.hours.rows"


def hours(page: str) -> str:
    """The landing's hours table (#kontakt), from its heading to the table's end."""
    return page.split('id="kontakt"')[1].split("</table>")[0]


def test_a_rows_slot_is_one_json_array_of_pairs_and_reads_anything_else_as_its_default():
    """copy.RowsSlot (20.10.2026): a table of rows of two texts, stored as
    one site_copy row, a JSON array of [days, hours] pairs, each cell
    cleaned as a text is. A cell may be empty; a row whose two cells are
    both empty is dropped, on the way in and on the way out. A stored text
    that cannot be read as such an array reads as the default rows, and an
    empty array is an emptied table."""
    slot = copy.SLOTS[HOURS]
    assert slot == copy.RowsSlot((("pon · sri · čet · pet", "07:00 – 20:00"), ("uto", "individualni termini"),
                                  ("sub · ned", "zatvoreno")), 12, 2000, "Radno vrijeme", ("dani", "sati"))
    assert copy.ROW_BLANK == ("dan", "sati")
    assert not [k for k in copy.SLOTS if re.fullmatch(r"info\.hours\.[dt]\d", k)]   # the six old slots are gone
    d = [list(row) for row in slot.default]
    assert copy.load_rows(None, slot) == d and copy.rows_for(HOURS, {}) == d

    rows = [["pon - pet", "07:00 – 21:00"], ["uto", ""], ["", "po dogovoru"]]
    raw = copy.dump_rows(rows)
    assert json.loads(raw) == rows and copy.load_rows(raw, slot) == rows and copy.rows_for(HOURS, {HOURS: raw}) == rows
    assert "pon · sri" in copy.dump_rows(slot.default)                     # readable as stored (no \u escapes)
    assert json.loads(copy.dump_rows([("  a   b ", " \n c \n\n\n d "), ("", " \n "), ("x", "")])) == [
        ["a b", "c\n\nd"], ["x", ""]]                                       # cleaned; two empty cells: the row goes
    assert copy.load_rows('[["a", "b"], ["", "  "], [" c ", ""]]', slot) == [["a", "b"], ["c", ""]]
    assert copy.load_rows("[]", slot) == []                                 # an emptied table stays empty
    for bad in ("", "nije json", "null", "{}", '"tekst"', "[1, 2]", '[["a"]]', '[["a", "b", "c"]]',
                '[["a", "b"], "c"]', '{"0": ["a", "b"]}'):
        assert copy.load_rows(bad, slot) == d, bad


def test_a_rows_slot_takes_cells_and_rows_added_and_removed_within_its_limits():
    """POST /copy/info.hours.rows, the editor's way: index + part + text
    sets a cell (cleaned, the cap every text has), and an EMPTY text leaves
    it empty: a row has no default per cell, the exception to "empty is the
    default". A row left with two empty cells goes; index + remove=1
    removes a row; add=1 appends one with the placeholders, at most twelve;
    reset=1 puts the default rows back. The answer is always the whole
    table, so the editor redraws it with fresh indexes. A rows slot takes
    no photo, as a text slot takes none."""
    make_user("ivan@test.local"); uid = make_user("trener@test.local", is_trainer=True)
    slot, d = copy.SLOTS[HOURS], [list(row) for row in copy.SLOTS[HOURS].default]
    assert TestClient(app).post(f"/copy/{HOURS}", data={"text": "x", "index": "0", "part": "0"}).status_code == 401
    assert client_for("ivan@test.local").post(f"/copy/{HOURS}", data={"add": "1"}).status_code == 403
    assert HOURS not in db.copy_texts()

    t = client_for("trener@test.local")
    def post(**data):
        return t.post(f"/copy/{HOURS}", data=data)

    r = post(text="  pon   -  pet ", index="0", part="0")                  # one cell, cleaned
    assert r.status_code == 200 and r.json() == {"ok": True, "rows": [["pon - pet", d[0][1]], d[1], d[2]], "default": False}
    assert post(text="07:00 – 21:00", index="0", part="1").json()["rows"][0] == ["pon - pet", "07:00 – 21:00"]
    assert json.loads(db.copy_texts()[HOURS]) == [["pon - pet", "07:00 – 21:00"], d[1], d[2]]   # one row, pairs
    r = post(text=" \n ", index="1", part="1")                              # emptied: the cell stays empty
    assert r.json() == {"ok": True, "rows": [["pon - pet", "07:00 – 21:00"], ["uto", ""], d[2]], "default": False}
    r = post(text="", index="1", part="0")                                  # and its other cell: the row goes
    assert r.json()["rows"] == [["pon - pet", "07:00 – 21:00"], d[2]]
    r = post(index="1", remove="1")                                         # ✕: a row goes
    assert r.json() == {"ok": True, "rows": [["pon - pet", "07:00 – 21:00"]], "default": False}
    r = post(add="1")                                                       # + Dodaj red: the placeholders, last
    assert r.json() == {"ok": True, "rows": [["pon - pet", "07:00 – 21:00"], ["dan", "sati"]], "default": False}
    assert json.loads(db.copy_texts()[HOURS]) == r.json()["rows"]

    for bad in ({"text": "x"}, {"text": "x", "part": "0"}, {"text": "x", "index": "2", "part": "0"},
                {"text": "x", "index": "-1", "part": "0"}, {"text": "x", "index": "dva", "part": "0"},
                {"remove": "1"}, {"index": "2", "remove": "1"}):              # no such row
        r = post(**bad)
        assert r.status_code == 400 and r.json() == {"ok": False, "error": "Nepoznat red."}, bad
    for bad in ({"text": "x", "index": "0"}, {"text": "x", "index": "0", "part": "2"},
                {"text": "x", "index": "0", "part": "dani"}):              # no such cell
        r = post(**bad)
        assert r.status_code == 400 and r.json() == {"ok": False, "error": "Nepoznato polje."}, bad
    r = post(text="x" * 2001, index="0", part="1")                          # the cap, every text's
    assert r.status_code == 400 and r.json()["error"] == "Najviše 2000 znakova — ovo ih ima 2001."
    assert post(text="x" * 2000, index="0", part="1").status_code == 200
    r = post(text=" Prvi red \n\n\n drugi red ", index="0", part="0")      # a cell keeps its line breaks
    assert r.json()["rows"][0][0] == "Prvi red\n\ndrugi red"
    assert json.loads(db.copy_texts()[HOURS]) == r.json()["rows"]           # nothing refused was stored
    for n in range(2, 12):                                                  # up to twelve rows...
        assert len(post(add="1").json()["rows"]) == n + 1
    r = post(add="1")                                                       # ...and not one more
    assert r.status_code == 400 and r.json() == {"ok": False, "error": "Najviše 12 redova."}
    assert len(json.loads(db.copy_texts()[HOURS])) == 12
    assert t.post(f"/copy/{HOURS}/slika", files={"slika": ("foto.jpg", picture(300, 200), "image/jpeg")}).json() == {
        "ok": False, "error": "Ovdje ne ide slika."}                        # no photo, as a text slot

    r = post(text="ignoriran", reset="1")                                   # Zadano: the whole default table
    assert r.json() == {"ok": True, "rows": d, "default": True} and HOURS not in db.copy_texts()
    for _ in d:                                                             # an emptied table stays empty...
        assert post(index="0", remove="1").status_code == 200
    assert db.copy_texts()[HOURS] == "[]"
    with db.session_scope() as s:                                           # who wrote it
        assert s.get(SiteCopy, HOURS).updated_by == uid
    page = TestClient(app).get("/").text                                    # ...a visitor gets no table
    assert "<table" not in page.split('id="kontakt"')[1].split("</section>")[0]
    after = t.get("/").text.split(f'<table data-rows="{HOURS}" data-max="2000" data-max-rows="12" '
                                  'data-label="Radno vrijeme" data-cell0="dani" data-cell1="sati">')[1]
    assert "<tr>" not in after.split("</table>")[0]                         # ...the editor an empty one to add to
    assert after.split("</table>")[1].lstrip().startswith('<button type="button" class="act ed-add">+ Dodaj red</button>')


def test_the_landing_prints_the_hours_from_their_rows():
    """The hours print from the slot: on a fresh database its three default
    rows, the days in td.d, the hours beside them; an emptied cell an empty
    <td> for a visitor (an empty .ed to click for the editor); a removed row
    is gone. The editor's cells name their row and cell in the bar ("Radno
    vrijeme, red 2: sati"), each row has its ✕, the table its "+ Dodaj
    red", which is gone at twelve rows."""
    make_user("trener@test.local", is_trainer=True)
    page = TestClient(app).get("/").text
    assert hours(page).count("<tr>") == 3
    for days, time in copy.SLOTS[HOURS].default:
        assert f'<tr><td class="d"><span class="t">{days}</span></td><td><span class="t">{time}</span></td></tr>' in page
    t = client_for("trener@test.local")
    t.post(f"/copy/{HOURS}", data={"text": "", "index": "1", "part": "1"})    # "uto", nothing beside it
    t.post(f"/copy/{HOURS}", data={"index": "2", "remove": "1"})              # sub · ned: gone
    table = hours(TestClient(app).get("/").text)
    assert '<tr><td class="d"><span class="t">uto</span></td><td></td></tr>' in table
    assert table.count("<tr>") == 2 and "sub · ned" not in table and "zatvoreno" not in table
    table = hours(t.get("/").text)
    cell = ('<td><span class="ed t" data-copy="info.hours.rows" data-index="1" data-part="1" data-max="2000" '
            'data-label="Radno vrijeme, red 2: sati"></span></td>')
    assert ('<tr><td class="d"><span class="ed t" data-copy="info.hours.rows" data-index="1" data-part="0" data-max="2000" '
            f'data-label="Radno vrijeme, red 2: dani">uto</span></td>{cell}<td class="ed-xc"><button type="button" '
            'class="ed-x" aria-label="Ukloni red 2">✕</button></td></tr>') in table
    assert table.count('class="ed-x"') == 2
    assert '<button type="button" class="act ed-add">+ Dodaj red</button>' in t.get("/").text
    for _ in range(10):
        t.post(f"/copy/{HOURS}", data={"add": "1"})
    page = t.get("/").text                                                  # twelve: no more to add
    assert hours(page).count("<tr>") == 12 and '<button type="button" class="act ed-add" hidden>+ Dodaj red</button>' in page


# ---------- the announcements: rows, edited through virtual keys ----------

def examples() -> list[int]:
    """The two example cards, as the migration leaves a database where
    nobody edited them (copy.ANNOUNCEMENT_EXAMPLES): their ids, in order."""
    ids = []
    for example in copy.ANNOUNCEMENT_EXAMPLES:
        a = db.add_announcement(None)
        for column, text in example.items():
            db.set_announcement_field(a.id, column, text, None)
        ids.append(a.id)
    return ids


def test_an_announcements_texts_are_edited_in_place_through_their_virtual_keys():
    make_user("ivan@test.local"); uid = make_user("trener@test.local", is_trainer=True)
    one, two = examples()
    key = f"aktualno.{one}.title"
    assert TestClient(app).post(f"/copy/{key}", data={"text": "x"}).status_code == 401
    assert client_for("ivan@test.local").post(f"/copy/{key}", data={"text": "x"}).status_code == 403
    assert db.announcement(one).title == "Treninzi za penziće"

    t = client_for("trener@test.local")
    r = t.post(f"/copy/{key}", data={"text": "  Treninzi   za\n penziće  "})   # cleaned as a slot's text is
    assert r.status_code == 200 and r.json() == {"ok": True, "text": "Treninzi za\npenziće", "default": False}
    assert db.announcement(one).title == "Treninzi za\npenziće" and db.announcement(one).updated_by == uid
    page = TestClient(app).get("/").text                                    # everyone reads it, in a .t span
    assert '<h2><span class="t">Treninzi za\npenziće</span></h2>' in page and f'data-copy="{key}"' not in page
    assert (f'<h2><span class="ed t" data-copy="{key}" data-max="2000" data-label="Najava 1: naslov">'
            "Treninzi za\npenziće</span></h2>") in t.get("/").text          # the editor's span names its card
    for field, column in (("tag", "tag"), ("when", "when_text"), ("text", "body"), ("cta", "cta")):
        r = t.post(f"/copy/aktualno.{two}.{field}", data={"text": f"Novo: {field}"})
        assert r.json() == {"ok": True, "text": f"Novo: {field}", "default": False}, field
        assert getattr(db.announcement(two), column) == f"Novo: {field}", field
    page = t.get("/").text
    for field, word in (("tag", "oznaka"), ("when", "termin"), ("text", "tekst"), ("cta", "gumb")):
        assert f'data-copy="aktualno.{two}.{field}" data-max="2000" data-label="Najava 2: {word}">Novo: {field}</span>' in page

    r = t.post(f"/copy/{key}", data={"text": "x" * 2001})                   # the cap, as a slot's
    assert r.status_code == 400 and r.json()["error"] == "Najviše 2000 znakova — ovo ih ima 2001."
    assert t.post(f"/copy/{key}", data={"text": "x" * 2000}).status_code == 200
    for blank in ("   ", " \n \n\n "):                                       # emptied, it stays empty (20.10.2026),
        t.post(f"/copy/{key}", data={"text": "Nešto."})                     # as an emptied slot does
        r = t.post(f"/copy/{key}", data={"text": blank})
        assert r.json() == {"ok": True, "text": "", "default": False} and db.announcement(one).title == ""
    t.post(f"/copy/{key}", data={"text": "Opet."})                          # reset=1 (Zadano): the new card's placeholder
    r = t.post(f"/copy/{key}", data={"text": "ignoriran", "reset": "1"})
    assert r.json() == {"ok": True, "text": "Nova najava", "default": True} and db.announcement(one).title == "Nova najava"

    for bad in ("aktualno.99.title", f"aktualno.{one}.naslov", f"aktualno.{one}.when_text", f"aktualno.{one}",
                f"aktualno.{one}.title.x", "aktualno.x.title", f"aktualno.0{one}.title", "aktualno.1234567890.title",
                "event1.title"):                                            # no such card, field or slot
        assert t.post(f"/copy/{bad}", data={"text": "x"}).status_code == 404, bad
    assert db.copy_texts() == {}                                            # none of it lands in site_copy


def test_an_announcement_is_switched_on_and_off_and_takes_nothing_else():
    make_user("ivan@test.local"); make_user("trener@test.local", is_trainer=True)
    one, _ = examples()
    key = f"aktualno.{one}.show"
    assert TestClient(app).post(f"/copy/{key}", data={"text": "off"}).status_code == 401
    assert client_for("ivan@test.local").post(f"/copy/{key}", data={"text": "off"}).status_code == 403
    assert db.announcement(one).shown is True

    t = client_for("trener@test.local")
    r = t.post(f"/copy/{key}", data={"text": "off"})                        # answered as a FlagSlot is
    assert r.status_code == 200 and r.json() == {"ok": True, "on": False, "default": False}
    assert db.announcement(one).shown is False
    r = t.post(f"/copy/{key}", data={"text": "on"})
    assert r.json() == {"ok": True, "on": True, "default": False} and db.announcement(one).shown is True
    for bad in ("maybe", "", " off", "OFF", "1"):                          # exactly "on" or "off"
        r = t.post(f"/copy/{key}", data={"text": bad})
        assert r.status_code == 400 and r.json() == {"ok": False, "error": "Nepoznata vrijednost."}, bad
    assert db.announcement(one).shown is True                               # a refused value changes nothing
    t.post(f"/copy/{key}", data={"text": "off"})                            # reset=1: on again
    r = t.post(f"/copy/{key}", data={"text": "off", "reset": "1"})
    assert r.json() == {"ok": True, "on": True, "default": True} and db.announcement(one).shown is True
    assert db.copy_texts() == {}


def test_the_announcements_show_what_is_on_and_the_editor_keeps_what_is_off():
    make_user("ivan@test.local"); make_user("trener@test.local", is_trainer=True)
    one, two = examples()
    first, second = (example["title"] for example in copy.ANNOUNCEMENT_EXAMPLES)
    page = TestClient(app).get("/").text                                    # both, in the hero:
    assert 'id="aktualno"' in page and first in page and second in page    # under the headline, above the photo
    assert page.index("<h1") < page.index('id="aktualno"') < page.index('class="stage"')
    assert page.count('<a class="act" href="/#kontakt"><span class="t">Javi nam se</span></a>') == 2
    assert '<div class="evs swipe-row" id="aktualno" data-auto="5000">' in page          # a phone's swipe row,
    assert '<div class="dots" role="group" aria-label="Aktualno" hidden></div>' in page  # its dots the script's

    db.set_announcement_shown(two, False)                                   # one off: gone from a visitor's page
    for c in (TestClient(app), client_for("ivan@test.local")):              # and a client's, the one left alone
        page = c.get("/").text
        assert first in page and second not in page and 'class="evs swipe-row single"' in page
        assert 'is-off"' not in page
    page = client_for("trener@test.local").get("/").text                    # the editor has it, marked off
    assert second in page and 'data-flag-group' in page and 'class="evs swipe-row single"' in page
    assert f'<article class="card event is-off" data-flag="aktualno.{two}.show" data-image="aktualno.{two}.image" id="najava-{two}">' in page

    db.set_announcement_shown(one, False)                                   # both off: not even their box
    page = TestClient(app).get("/").text
    assert 'id="aktualno"' not in page and first not in page and second not in page and 'aria-label="Aktualno"' not in page
    page = client_for("trener@test.local").get("/").text                    # the editor keeps both, and the box
    assert '<div class="evs swipe-row is-off" id="aktualno"' in page and first in page and second in page
    assert page.count('<article class="card event is-off" data-flag="') == 2
    assert page.count('aria-pressed="false">Skriveno</button>') == 2


ADD = '<form method="post" action="/aktualno/nova" class="ed-add-ann"><button type="submit" class="act">+ Dodaj najavu</button></form>'
DROP = '<button type="submit" aria-label="Obriši najavu">Obriši najavu</button></form>'


def test_a_visitor_gets_the_shown_cards_in_order_and_only_the_editor_adds_and_deletes():
    make_user("ivan@test.local"); make_user("trener@test.local", is_trainer=True)
    ids = [db.add_announcement(None).id for _ in range(3)]
    for i, title in zip(ids, ("Prva najava", "Druga najava", "Treća najava")):
        db.set_announcement_field(i, "title", title, None)
    db.set_announcement_shown(ids[1], False)
    for c in (TestClient(app), client_for("ivan@test.local")):
        page = c.get("/").text                                              # the shown ones, in creation order
        assert "Druga najava" not in page and page.index("Prva najava") < page.index("Treća najava")
        assert page.count('<article class="card event">') == 2
        for mark in (ADD, DROP, 'action="/aktualno/', 'class="ed-ann-x"', 'class="ed-add-ann"'):
            assert mark not in page, mark
    page = client_for("trener@test.local").get("/").text                    # the editor: every one, in order,
    assert page.index("Prva najava") < page.index("Druga najava") < page.index("Treća najava")
    assert page.count(DROP) == 3 and page.count(ADD) == 1                   # each with its "Obriši najavu"
    for n, i in enumerate(ids, start=1):
        assert f'<form method="post" action="/aktualno/{i}/obrisi" class="ed-ann-x">{DROP}' in page
        assert f'data-label="Najava {n}: naslov">' in page                  # the bar names a card by its place
    # "+ Dodaj najavu" after the row's dots, before the photo
    assert page.index('<div class="dots" role="group" aria-label="Aktualno" hidden></div>') < page.index(ADD) < page.index('class="stage"')


def test_two_quick_adds_never_pass_the_cap():
    """Eight is the cap even when taps race: with six cards, six adds at
    once land two (the count and the next position are read under a lock),
    and no position is taken twice."""
    for _ in range(6):
        db.add_announcement(None)
    landed = []
    threads = [threading.Thread(target=lambda: landed.append(db.add_announcement(None) is not None)) for _ in range(6)]
    for th in threads: th.start()
    for th in threads: th.join()
    assert sorted(landed) == [False] * 4 + [True] * 2
    assert [a.position for a in db.announcements(all=True)] == list(range(1, 9))


# ---------- the announcements' order: ↑ / ↓ (29.10.2026) ----------
#
# The owner: "Lets make it so that Amir can change the order of these
# announcement pages as well as edit them and create/remove them." They
# showed in creation order; each card's ↑ / ↓ in edit mode swap it with its
# neighbour (db.move_announcement, POST /aktualno/{id}/pomak).

FIVE = ("QMOVE 2 X 60", "ŽENE 40+", "MUŠKARCI 40+", "POSTPARTUM", "SKI READY")   # the gym owner's five, as on prod


def five() -> list[int]:
    """Five cards titled as the gym owner's are, in that order: their ids."""
    ids = []
    for title in FIVE:
        a = db.add_announcement(None)
        db.set_announcement_field(a.id, "title", title, None)
        ids.append(a.id)
    return ids


def titles(all: bool = True) -> list[str]:
    """The cards' titles in the order the landing shows them (every card's, or the shown ones')."""
    return [a.title for a in db.announcements(all=all)]


def test_an_announcement_moves_one_place_up_or_down():
    """db.move_announcement swaps a card with its neighbour in the editor's
    order, every card's, the hidden too: "gore" the one before it, "dolje"
    the one after. The two positions trade (a gap a deleted card left does
    not matter: the neighbours trade their values) and the moved card
    records who moved it. At either end, for a card that is not there and
    for a direction that is neither, nothing moves (False). The landing
    follows, a visitor's shown cards and the editor's every one, numbered
    by their new places."""
    make_user("ivan@test.local"); uid = make_user("trener@test.local", is_trainer=True)
    q, z, m, p, s = five()
    assert db.move_announcement(m, "gore", uid) is True                     # MUŠKARCI 40+ before ŽENE 40+
    assert titles() == ["QMOVE 2 X 60", "MUŠKARCI 40+", "ŽENE 40+", "POSTPARTUM", "SKI READY"]
    assert db.announcement(m).updated_by == uid and db.announcement(z).updated_by is None   # the moved one's
    assert db.move_announcement(m, "dolje", uid) is True                    # and back
    assert titles() == list(FIVE)
    db.set_announcement_shown(p, False)                                     # a hidden card keeps its place
    assert db.move_announcement(s, "gore", uid) is True                     # SKI READY passes the hidden POSTPARTUM
    assert titles() == ["QMOVE 2 X 60", "ŽENE 40+", "MUŠKARCI 40+", "SKI READY", "POSTPARTUM"]
    assert titles(all=False) == ["QMOVE 2 X 60", "ŽENE 40+", "MUŠKARCI 40+", "SKI READY"]
    for ann_id, way in ((q, "gore"), (p, "dolje"), (99999, "gore"), (z, "lijevo"), (z, ""), (z, "GORE")):
        assert db.move_announcement(ann_id, way, uid) is False, (ann_id, way)
    assert titles() == ["QMOVE 2 X 60", "ŽENE 40+", "MUŠKARCI 40+", "SKI READY", "POSTPARTUM"]
    assert [a.position for a in db.announcements(all=True)] == [1, 2, 3, 4, 5]

    db.delete_announcement(z)                                               # a gap: 1, 3, 4, 5
    assert db.move_announcement(m, "gore", uid) is True                     # across it: the two trade 1 and 3
    assert [(a.title, a.position) for a in db.announcements(all=True)] == [
        ("MUŠKARCI 40+", 1), ("QMOVE 2 X 60", 3), ("SKI READY", 4), ("POSTPARTUM", 5)]

    for c in (TestClient(app), client_for("ivan@test.local")):              # a visitor's landing: the shown ones,
        page = c.get("/").text                                              # in the new order
        at = [page.index(t) for t in ("MUŠKARCI 40+", "QMOVE 2 X 60", "SKI READY")]
        assert at == sorted(at) and "POSTPARTUM" not in page
    page = client_for("trener@test.local").get("/").text                    # the editor's: every one, numbered anew
    for n, ann_id in enumerate((m, q, s, p), start=1):
        assert f'data-copy="aktualno.{ann_id}.title" data-max="2000" data-label="Najava {n}: naslov">' in page, n
        assert f'aria-label="Najava {n}: jedno mjesto gore"' in page.split(f'id="najava-{ann_id}">')[1].split("</article>")[0]


def test_only_the_editor_moves_a_card_and_it_comes_back_to_it():
    """POST /aktualno/{id}/pomak (smjer gore or dolje): a guest is sent to
    log in and a client gets 403, nothing moved. The trainer's move comes
    back 303 to /#najava-<id>, the editor's card; so does a move at either
    end, of a card that is not there or with no direction (or one that is
    neither), nothing moved."""
    make_user("ivan@test.local"); uid = make_user("trener@test.local", is_trainer=True)
    q, z, m, p, s = five()
    path = f"/aktualno/{z}/pomak"
    r = TestClient(app).post(path, data={"smjer": "gore"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"
    assert client_for("ivan@test.local").post(path, data={"smjer": "gore"}, follow_redirects=False).status_code == 403
    assert titles() == list(FIVE)

    t = client_for("trener@test.local")
    r = t.post(path, data={"smjer": "gore"}, follow_redirects=False)        # ŽENE 40+ first
    assert r.status_code == 303 and r.headers["location"] == f"/#najava-{z}"
    assert titles() == ["ŽENE 40+", "QMOVE 2 X 60", "MUŠKARCI 40+", "POSTPARTUM", "SKI READY"]
    assert db.announcement(z).updated_by == uid
    r = t.post(f"/aktualno/{q}/pomak", data={"smjer": "dolje"}, follow_redirects=False)   # QMOVE one down
    assert r.status_code == 303 and r.headers["location"] == f"/#najava-{q}"
    assert titles() == ["ŽENE 40+", "MUŠKARCI 40+", "QMOVE 2 X 60", "POSTPARTUM", "SKI READY"]
    for ann_id, data in ((z, {"smjer": "gore"}), (s, {"smjer": "dolje"}), (99999, {"smjer": "gore"}),
                         (m, {"smjer": "lijevo"}), (m, {})):
        r = t.post(f"/aktualno/{ann_id}/pomak", data=data, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == f"/#najava-{ann_id}", (ann_id, data)
    assert titles() == ["ŽENE 40+", "MUŠKARCI 40+", "QMOVE 2 X 60", "POSTPARTUM", "SKI READY"]


# one card's ↑ / ↓, as the editor's landing prints them: its id, the
# card's number in each label, and whether each arrow is disabled
MOVES = re.compile(r'<form method="post" action="/aktualno/(\d+)/pomak" class="ed-ann-mv">'
                   r'<button type="submit" class="ed-mv" name="smjer" value="gore" '
                   r'aria-label="Najava (\d): jedno mjesto gore"( disabled)?>↑</button>\s*'
                   r'<button type="submit" class="ed-mv" name="smjer" value="dolje" '
                   r'aria-label="Najava (\d): jedno mjesto dolje"( disabled)?>↓</button></form>')


def test_the_editor_gets_the_arrows_on_every_card_and_a_visitor_nothing():
    """The editor's landing: every card, a hidden one too, carries its
    ↑ / ↓, one form each, between the photo's pills and "Obriši najavu";
    each arrow is named by its card's place ("Najava 2: jedno mjesto
    gore"); the first card's ↑ and the last one's ↓ are disabled; each card
    is its article, id najava-<id>, where a move comes back. A visitor's
    landing (a guest's, a client's) carries none of it: no pomak, no
    ed-ann-mv, no ed-mv and no id="najava-" in its body, and its articles
    are as they were."""
    make_user("ivan@test.local"); make_user("trener@test.local", is_trainer=True)
    ids = five()
    db.set_announcement_shown(ids[2], False)
    page = client_for("trener@test.local").get("/").text
    forms = MOVES.findall(page)
    assert [int(f[0]) for f in forms] == ids
    assert [(f[1], f[3]) for f in forms] == [(str(n), str(n)) for n in range(1, 6)]
    assert [(bool(f[2]), bool(f[4])) for f in forms] == [(True, False)] + [(False, False)] * 3 + [(False, True)]
    for ann_id in ids:
        card = page.split(f'id="najava-{ann_id}">')[1].split("</article>")[0]
        assert card.index('class="ed-img"') < card.index('class="ed-ann-mv"') < card.index('class="ed-ann-x"'), ann_id
    assert page.count('id="najava-') == 5
    for c in (TestClient(app), client_for("ivan@test.local")):
        page = c.get("/").text
        body = page[page.index("<body"):]
        for mark in ("pomak", "ed-ann-mv", "ed-mv", 'id="najava-'):
            assert mark not in body, mark
        assert body.count('<article class="card event">') == 4 == body.count("<article")


def test_moves_at_once_keep_every_card_in_one_place():
    """Taps at the same moment (two editors, or a finger that does not
    wait): each move reads the order and swaps under the table lock, so no
    two interleave. Whatever order they leave, every card holds one place
    and no place two (the deferred constraint refuses a commit otherwise),
    and none of them fails."""
    ids = five()
    done, failed = [], []

    def move(ann_id: int, way: str) -> None:
        try:
            done.append(db.move_announcement(ann_id, way))
        except Exception as e:                      # a deadlock, or two cards in one place
            failed.append(repr(e))

    threads = ([threading.Thread(target=move, args=(ids[1], "dolje")) for _ in range(4)]
               + [threading.Thread(target=move, args=(ids[3], "gore")) for _ in range(4)])
    for th in threads: th.start()
    for th in threads: th.join()
    assert failed == [] and len(done) == 8
    cards = db.announcements(all=True)
    assert sorted(a.id for a in cards) == sorted(ids) and [a.position for a in cards] == [1, 2, 3, 4, 5]


# ---------- the announcements' photos ----------

UNSUPPORTED = {"ok": False, "error": "Nepodržan format — dozvoljeno: jpg, png, webp."}


def picture(w: int, h: int, fmt: str = "JPEG", orientation: int | None = None, mode: str = "RGB") -> bytes:
    """A real image, made here: Pillow has to open what is posted. A JPEG
    carries EXIF, a camera's make and, when given, the orientation a phone
    stores instead of turning the pixels."""
    im, buf, extra = Image.new(mode, (w, h), (180, 60, 40, 128)[:len(mode)]), io.BytesIO(), {}
    if fmt == "JPEG":
        exif = Image.Exif()
        exif[0x010F] = "QMT testna kamera"                                 # Make
        if orientation:
            exif[0x0112] = orientation                                      # Orientation
        extra["exif"] = exif.tobytes()
    im.save(buf, fmt, **extra)
    return buf.getvalue()


def stored(r, ann_id: int) -> str:
    """The name a good upload to card `ann_id` answers with."""
    d = r.json()
    m = re.fullmatch(rf"/slika/(aktualno-{ann_id}-[0-9a-f]{{16}}\.jpg)", d.get("url") or "")
    assert r.status_code == 200 and d["ok"] is True and m, d
    return m.group(1)


def test_a_photo_goes_up_only_from_an_editor_and_only_as_a_real_image():
    make_user("ivan@test.local"); make_user("trener@test.local", is_trainer=True)
    one, _ = examples(); url = f"/copy/aktualno.{one}.image/slika"
    good = {"slika": ("foto.jpg", picture(300, 200), "image/jpeg")}

    r = TestClient(app).post(url, files=good)
    assert r.status_code == 401 and r.json()["ok"] is False
    assert client_for("ivan@test.local").post(url, files=good).status_code == 403

    t = client_for("trener@test.local")
    for unknown in ("no.such.slot", "aktualno.99.image", f"aktualno.{one}.slika", "event1.image"):
        assert t.post(f"/copy/{unknown}/slika", files=good).status_code == 404, unknown
    for text in (f"aktualno.{one}.title", f"aktualno.{one}.show", "hero.kicker"):   # a text, or the switch,
        r = t.post(f"/copy/{text}/slika", files=good)                              # takes no photo
        assert r.status_code == 400 and r.json() == {"ok": False, "error": "Ovdje ne ide slika."}, text
    for name, data in (("foto.txt", b"samo tekst"), ("foto.gif", picture(30, 20, "GIF")),   # by the name,
                       ("foto.jpg", b"ovo nije slika"), ("foto.jpg", picture(30, 20, "GIF")),  # and by what is in it:
                       ("foto.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 64), ("foto.jpg", b"")):  # Pillow must open it
        r = t.post(url, files={"slika": (name, data, "image/jpeg")})
        assert r.status_code == 400 and r.json() == UNSUPPORTED, name
    r = t.post(url)                                                         # no file at all
    assert r.status_code == 400 and r.json() == UNSUPPORTED
    r = t.post(url, files={"slika": ("velika.jpg", b"\0" * (16 * 1024 * 1024), "image/jpeg")})
    assert r.status_code == 400 and r.json() == {"ok": False, "error": "Slika je veća od 15 MB."}
    assert db.announcement(one).image is None                               # nothing recorded, nothing stored
    assert not config.MEDIA_DIR.exists() or not any(config.MEDIA_DIR.iterdir())


def test_a_photo_is_stored_upright_small_and_bare_and_its_card_shows_it_to_everyone():
    make_user("ivan@test.local"); make_user("trener@test.local", is_trainer=True)
    one, two = examples(); t = client_for("trener@test.local")
    # a phone's photo, its pixels on their side and EXIF orientation 6 to turn them
    name = stored(t.post(f"/copy/aktualno.{one}.image/slika",
                         files={"slika": ("IMG_0001.JPG", picture(2400, 1600, orientation=6), "image/jpeg")}), one)
    path = config.MEDIA_DIR / name
    assert db.announcement(one).image == name and path.is_file()
    with Image.open(path) as im:
        assert im.format == "JPEG" and im.size == (1067, 1600)             # upright, its long side 1600
        assert im.info.get("progressive") and not im.getexif() and "exif" not in im.info   # no camera, no place

    for c in (TestClient(app), client_for("ivan@test.local")):             # a visitor and a client: card 1 on the photo
        page = c.get("/").text
        assert re.search(r'<article class="card event has-img" data-photo>\s*<img class="bg" src="/slika/'
                         + re.escape(name) + r'" alt="" loading="eager" decoding="async">\s*<span class="tag">', page)
        assert page.count('class="card event has-img"') == 1 and page.count('<article class="card event">') == 1
        for mark in ("data-image", 'class="ed-img"', 'class="ed-img-x"', 'id="edImgFile"'):
            assert mark not in page, mark
    page = t.get("/").text                                                  # the editor: both cards take a photo
    assert f'<article class="card event has-img" data-photo data-flag="aktualno.{one}.show" data-image="aktualno.{one}.image" id="najava-{one}">' in page
    assert f'<article class="card event" data-flag="aktualno.{two}.show" data-image="aktualno.{two}.image" id="najava-{two}">' in page
    assert re.search(rf'<button type="button" class="ed-img" data-copy="aktualno\.{one}\.image" data-label="Najava 1: slika">'
                     r'Promijeni sliku</button>\s*<button type="button" class="ed-img-x" aria-label="Ukloni sliku" '
                     rf'data-copy="aktualno\.{one}\.image">Ukloni sliku</button>', page)
    assert (f'<button type="button" class="ed-img" data-copy="aktualno.{two}.image" data-label="Najava 2: slika">'
            'Dodaj sliku</button>') in page
    assert page.count('class="ed-img-x"') == 1 and page.count('id="edImgFile"') == 1

    r = TestClient(app).get(f"/slika/{name}")                              # anyone gets it, to keep for a year
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg" and r.content == path.read_bytes()
    assert r.headers["cache-control"] == "public, max-age=31536000, immutable"
    db.set_announcement_shown(one, False)                                   # a hidden card's too: its editor sees it
    assert TestClient(app).get(f"/slika/{name}").status_code == 200
    (config.MEDIA_DIR / "3f9a1c2b4d5e6f70.jpg").write_bytes(path.read_bytes())   # a programme's media: on no card
    for other in ("nema.jpg", "3f9a1c2b4d5e6f70.jpg", "../x", "..%2Fx", "..jpg"):
        assert TestClient(app).get(f"/slika/{other}").status_code == 404, other


def test_a_new_photo_replaces_the_old_and_ukloni_takes_photo_and_row():
    make_user("ivan@test.local"); make_user("trener@test.local", is_trainer=True)
    one, _ = examples(); t = client_for("trener@test.local"); key = f"aktualno.{one}.image"
    names = [stored(t.post(f"/copy/{key}/slika", files={"slika": (f, data, kind)}), one) for f, data, kind in (
        ("prva.jpeg", picture(2400, 1600), "image/jpeg"),
        ("druga.webp", picture(800, 600, "WEBP"), "image/webp"),
        ("treca.png", picture(300, 200, "PNG", mode="RGBA"), "image/png"))]   # small, with transparency
    assert len(set(names)) == 3 and db.announcement(one).image == names[2]
    assert [n for n in names if (config.MEDIA_DIR / n).exists()] == names[2:]   # each one replaced the one before
    assert [TestClient(app).get(f"/slika/{n}").status_code for n in names] == [404, 404, 200]   # nor is it served
    with Image.open(config.MEDIA_DIR / names[2]) as im:
        assert im.format == "JPEG" and im.mode == "RGB" and im.size == (300, 200)   # a JPEG, never enlarged

    r = t.post(f"/copy/{key}", data={"text": names[2]})                     # no text ever lands on a card's photo
    assert r.status_code == 400 and r.json() == {"ok": False, "error": f"Sliku šalje /copy/{key}/slika."}
    assert TestClient(app).post(f"/copy/{key}", data={"reset": "1"}).status_code == 401
    assert client_for("ivan@test.local").post(f"/copy/{key}", data={"reset": "1"}).status_code == 403
    assert db.announcement(one).image == names[2] and (config.MEDIA_DIR / names[2]).is_file()

    r = t.post(f"/copy/{key}", data={"reset": "1"})                         # Ukloni sliku: the name and the file go
    assert r.status_code == 200 and r.json() == {"ok": True, "url": None, "default": True}
    assert db.announcement(one).image is None and not any(config.MEDIA_DIR.iterdir())
    page = TestClient(app).get("/").text                                    # and the card is plain again
    assert 'class="card event has-img"' not in page and "/slika/" not in page
    assert page.count('<article class="card event">') == 2
    page = t.get("/").text
    assert 'data-label="Najava 1: slika">Dodaj sliku</button>' in page and 'class="ed-img-x"' not in page
    assert t.post(f"/copy/{key}", data={"reset": "1"}).json() == {"ok": True, "url": None, "default": True}   # none: the same

    with pytest.raises(ValueError):                                         # a name that is a path is no photo
        db.set_announcement_image(one, "../../.env")
    assert db.announcement(one).image is None


def test_a_photo_sent_for_a_card_deleted_meanwhile_is_not_kept(monkeypatch):
    """The card is deleted while its photo goes up (stored, not yet
    recorded): the answer is 404 and the new file goes too, so nothing is
    left in storage that no card names."""
    make_user("trener@test.local", is_trainer=True)
    one, _ = examples(); t = client_for("trener@test.local")
    save = storage.save

    def save_then_delete(name, local_path, content_type):
        save(name, local_path, content_type)
        db.delete_announcement(one)
    monkeypatch.setattr(storage, "save", save_then_delete)
    r = t.post(f"/copy/aktualno.{one}.image/slika", files={"slika": ("foto.jpg", picture(300, 200), "image/jpeg")})
    assert r.status_code == 404 and r.json() == {"ok": False, "error": "Nepoznat tekst."}
    assert db.announcement(one) is None and not any(config.MEDIA_DIR.iterdir())


def test_the_editor_adds_cards_up_to_eight_and_deletes_them_with_their_photos():
    make_user("ivan@test.local"); uid = make_user("trener@test.local", is_trainer=True)
    for path in ("/aktualno/nova", "/aktualno/1/obrisi"):                  # a guest logs in first; a client may not
        r = TestClient(app).post(path, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/login", path
        assert client_for("ivan@test.local").post(path, follow_redirects=False).status_code == 403, path
    assert db.announcements(all=True) == []

    t = client_for("trener@test.local")                                     # none at all: the editor's box is
    box = t.get("/").text.split('id="aktualno"')[1].split('class="stage"')[0]   # empty but for "+ Dodaj najavu"
    assert "<article" not in box and ADD in box
    assert 'id="aktualno"' not in TestClient(app).get("/").text            # a visitor gets nothing

    for _ in range(8):
        r = t.post("/aktualno/nova", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/#aktualno"
    cards = db.announcements(all=True)
    assert [a.position for a in cards] == list(range(1, 9))                 # in creation order
    for a in cards:                                                         # the placeholders, shown, no photo
        assert {column: getattr(a, column) for column in copy.ANNOUNCEMENT_BLANK} == copy.ANNOUNCEMENT_BLANK
        assert a.shown and a.image is None and a.updated_by == uid
    assert TestClient(app).get("/").text.count('<article class="card event">') == 8
    page = t.get("/").text
    assert ADD not in page and page.count(DROP) == 8                        # full: no "+ Dodaj najavu"
    r = t.post("/aktualno/nova", follow_redirects=False)                    # a ninth is refused, and he is told
    assert r.status_code == 303 and r.headers["location"] == "/?error=Najvi%C5%A1e+8+najava.#aktualno"
    assert len(db.announcements(all=True)) == 8
    assert '<span>Najviše 8 najava.</span>' in t.get(r.headers["location"]).text

    first = cards[0]                                                        # one with a photo
    config.MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    photo = config.MEDIA_DIR / f"aktualno-{first.id}-0123456789abcdef.jpg"
    photo.write_bytes(picture(300, 200))
    db.set_announcement_image(first.id, photo.name)
    assert client_for("ivan@test.local").post(f"/aktualno/{first.id}/obrisi", follow_redirects=False).status_code == 403
    assert db.announcement(first.id) is not None and photo.is_file()
    r = t.post(f"/aktualno/{first.id}/obrisi", follow_redirects=False)      # Obriši najavu: the card, then its photo
    assert r.status_code == 303 and r.headers["location"] == "/#aktualno"
    assert db.announcement(first.id) is None and not photo.exists()
    assert TestClient(app).get(f"/slika/{photo.name}").status_code == 404
    r = t.post(f"/aktualno/{first.id}/obrisi", follow_redirects=False)      # gone already: nothing to do
    assert r.status_code == 303 and r.headers["location"] == "/#aktualno" and len(db.announcements(all=True)) == 7
    assert ADD in t.get("/").text                                           # room again,
    t.post("/aktualno/nova")                                                # and a new card comes last
    assert [a.position for a in db.announcements(all=True)] == list(range(2, 10))


def _migration(file: str):
    path = pathlib.Path(__file__).parents[1] / "alembic" / "versions" / file
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return mod


def test_the_migration_turns_the_two_announcement_slots_into_rows():
    """b48179fcf538: the event1.* / event2.* rows of site_copy become the
    first two announcements, what was edited where it was, else the old
    defaults (its own copy, which must agree with copy.ANNOUNCEMENT_EXAMPLES);
    the switch and the photo carried over; the event rows gone. And back."""
    mig = _migration("b48179fcf538_announcements.py"); uid = make_user("trener@test.local", is_trainer=True)
    with db.engine.begin() as conn:                                         # nobody edited them: the two examples
        mig.fold_events(conn)
    cards = db.announcements()
    assert [{column: getattr(a, column) for column in copy.ANNOUNCEMENT_BLANK} for a in cards] == list(copy.ANNOUNCEMENT_EXAMPLES)
    assert [(a.position, a.shown, a.image, a.updated_by) for a in cards] == [(1, True, None, None), (2, True, None, None)]
    for a in cards:
        db.delete_announcement(a.id)

    for key, text in [("event1.title", "Treninzi za umirovljenike"), ("event1.show", "off"),
                      ("event1.image", "aktualno-1-0123456789abcdef.jpg"),
                      ("event2.cta", "Prijavi se"), ("event2.show", "on"), ("event2.image", "../../.env"),
                      ("hero.kicker", "Ostaje kakav jest.")]:
        db.set_copy(key, text, uid)
    with db.engine.begin() as conn:
        mig.fold_events(conn)
    one, two = db.announcements(all=True)
    assert {column: getattr(one, column) for column in copy.ANNOUNCEMENT_BLANK} == {
        **copy.ANNOUNCEMENT_EXAMPLES[0], "title": "Treninzi za umirovljenike"}
    assert (one.position, one.shown, one.image, one.updated_by) == (1, False, "aktualno-1-0123456789abcdef.jpg", uid)
    assert {column: getattr(two, column) for column in copy.ANNOUNCEMENT_BLANK} == {**copy.ANNOUNCEMENT_EXAMPLES[1], "cta": "Prijavi se"}
    assert (two.position, two.shown, two.image) == (2, True, None)          # a path is no photo
    assert db.copy_texts() == {"hero.kicker": "Ostaje kakav jest."}         # the event rows gone, the rest kept
    page = TestClient(app).get("/").text                                    # and the page reads the rows
    assert "Prijavi se" in page and "Treninzi za umirovljenike" not in page and 'data-photo>' not in page

    with db.engine.begin() as conn:                                         # the way back: what differs from the defaults
        mig.unfold_events(conn)
    assert db.copy_texts() == {"hero.kicker": "Ostaje kakav jest.", "event1.title": "Treninzi za umirovljenike",
                               "event1.show": "off", "event1.image": "aktualno-1-0123456789abcdef.jpg",
                               "event2.cta": "Prijavi se"}


def test_the_migration_defers_the_position_constraint_and_back():
    """b18ebed39701, run for real on qmt_test as a database from before it
    is: there uq_announcements_position is immediate, and a swap of two
    cards is refused at its first UPDATE (two cards in one place for a
    moment), nothing moved. After it the constraint is DEFERRABLE
    INITIALLY DEFERRED (pg_constraint) and the swap commits; no row
    changes. Downgrade makes it immediate again, the rows as they are."""
    mig = _migration("b18ebed39701_announcements_position_deferred.py")
    assert (mig.revision, mig.down_revision) == ("b18ebed39701", "5c1e7a9d2b48")
    _, z, *_ = five()

    def deferred() -> tuple[bool, bool]:
        with db.engine.connect() as conn:
            return tuple(conn.execute(sa_text("SELECT condeferrable, condeferred FROM pg_constraint "
                                              "WHERE conname = 'uq_announcements_position'")).one())

    with db.engine.begin() as conn:                                         # the constraint as before the revision
        conn.execute(sa_text("ALTER TABLE announcements DROP CONSTRAINT uq_announcements_position"))
        conn.execute(sa_text("ALTER TABLE announcements ADD CONSTRAINT uq_announcements_position UNIQUE (position)"))
    assert deferred() == (False, False)
    with pytest.raises(IntegrityError):
        db.move_announcement(z, "gore")
    assert titles() == list(FIVE)
    with db.engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        mig.upgrade()
    assert deferred() == (True, True)
    assert titles() == list(FIVE) and [a.position for a in db.announcements(all=True)] == [1, 2, 3, 4, 5]
    assert db.move_announcement(z, "gore") is True and titles()[:2] == ["ŽENE 40+", "QMOVE 2 X 60"]
    with db.engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        mig.downgrade()
    assert deferred() == (False, False)
    assert titles() == ["ŽENE 40+", "QMOVE 2 X 60", "MUŠKARCI 40+", "POSTPARTUM", "SKI READY"]


# ---------- the gym's cards: rows, edited through virtual keys ----------

def gym_examples() -> list[int]:
    """The gym's two cards, Dvorana and Individualno, as the migration
    leaves a database where nobody edited them (copy.GYM_CARD_EXAMPLES,
    their plans with them): their ids, in order."""
    return [db.add_gym_card(None, example).id for example in copy.GYM_CARD_EXAMPLES]


def upitnik_examples() -> None:
    """The upitnik's fifteen questions, as the migration leaves a database
    where nobody edited them (copy.UPITNIK_DEFAULT_QUESTIONS): /upitnik's
    slots around the questions (a part's heading, yes / no, the pain
    sentence) print on their steps. The questions' own words are rows,
    tests/test_upitnik.py."""
    for question in copy.UPITNIK_DEFAULT_QUESTIONS:
        db.add_upitnik_question(None, question)


def gym_texts(card_id: int) -> dict:
    """A gym card's row, spelled as copy.GYM_CARD_EXAMPLES spells one."""
    g = db.gym_card(card_id)
    return {**{column: getattr(g, column) for column in copy.GYM_CARD_COLUMNS.values()},
            "points": tuple(g.point_items), "extra": tuple(g.extra_items), "plans": g.plans}


def test_a_gym_cards_texts_are_edited_in_place_through_their_virtual_keys():
    make_user("ivan@test.local"); uid = make_user("trener@test.local", is_trainer=True)
    one, two = gym_examples()
    key = f"dvorana.{one}.title"
    assert TestClient(app).post(f"/copy/{key}", data={"text": "x"}).status_code == 401
    assert client_for("ivan@test.local").post(f"/copy/{key}", data={"text": "x"}).status_code == 403
    assert db.gym_card(one).title == "Dvorana"

    t = client_for("trener@test.local")
    r = t.post(f"/copy/{key}", data={"text": "  Grupa   do\n 10  "})           # cleaned as a slot's text is
    assert r.status_code == 200 and r.json() == {"ok": True, "text": "Grupa do\n10", "default": False}
    assert db.gym_card(one).title == "Grupa do\n10" and db.gym_card(one).updated_by == uid
    page = TestClient(app).get("/").text                                    # everyone reads it, in a .t span
    assert '<h3><span class="t">Grupa do\n10</span></h3>' in page and f'data-copy="{key}"' not in page
    assert (f'<h3><span class="ed t" data-copy="{key}" data-max="2000" data-label="Kartica 1: naziv">'
            "Grupa do\n10</span></h3>") in t.get("/").text                 # the editor's span names its card
    words = {"lead": "podnaslov", "price": "mjesečna cijena", "unit": "uz mjesečnu cijenu",
             "year_price": "godišnja cijena", "year_unit": "uz godišnju cijenu"}
    third = db.add_gym_card(None).id                                        # a card of no plan: its own price shows
    for field in words:
        r = t.post(f"/copy/dvorana.{third}.{field}", data={"text": f"Novo: {field}"})
        assert r.json() == {"ok": True, "text": f"Novo: {field}", "default": False}, field
        assert getattr(db.gym_card(third), field) == f"Novo: {field}", field
    page = t.get("/").text
    for field, word in words.items():
        assert (f'data-copy="dvorana.{third}.{field}" data-max="2000" data-label="Kartica 3: {word}">'
                f"Novo: {field}</span>") in page, field

    r = t.post(f"/copy/{key}", data={"text": "x" * 2001})                   # the cap, as a slot's
    assert r.status_code == 400 and r.json()["error"] == "Najviše 2000 znakova — ovo ih ima 2001."
    assert t.post(f"/copy/{key}", data={"text": "x" * 2000}).status_code == 200
    for field in ("title", "lead", "price", "unit", "year_price", "year_unit"):
        blank = copy.GYM_CARD_BLANK[field]                                  # emptied, it stays empty (20.10.2026),
        t.post(f"/copy/dvorana.{two}.{field}", data={"text": "Nešto."})      # as an emptied slot does
        r = t.post(f"/copy/dvorana.{two}.{field}", data={"text": " \n \n\n "})
        assert r.json() == {"ok": True, "text": "", "default": False}, field
        assert getattr(db.gym_card(two), field) == "", field
        t.post(f"/copy/dvorana.{two}.{field}", data={"text": "Opet."})       # reset=1 (Zadano): the new card's placeholder
        r = t.post(f"/copy/dvorana.{two}.{field}", data={"text": "ignoriran", "reset": "1"})
        assert r.json() == {"ok": True, "text": blank, "default": True}, field
        assert getattr(db.gym_card(two), field) == blank, field
    assert db.gym_card(two).plans == copy.GYM_CARD_EXAMPLES[1]["plans"]     # its plans: no key reaches them

    for bad in ("dvorana.99.title", f"dvorana.{one}.naziv", f"dvorana.{one}.shown", f"dvorana.{one}.plans",
                f"dvorana.{one}.image", f"dvorana.{one}.position", f"dvorana.{one}.Title", f"dvorana.{one}",
                f"dvorana.{one}.title.x", "dvorana.x.title", f"dvorana.0{one}.title", "dvorana.1234567890.title",
                f"aktualno.{one}.title", "offer.dvorana.title", "offer.individualno.points"):   # no such card, field or slot
        assert t.post(f"/copy/{bad}", data={"text": "x"}).status_code == 404, bad
    assert db.copy_texts() == {}                                            # none of it lands in site_copy


def test_a_gym_cards_bullets_are_a_list_edited_item_by_item():
    """dvorana.<id>.points is edited as a list slot is: an item by its
    index, n appends, an empty text removes, at most 12 items of 2000
    characters; Zadano (reset=1) puts the new card's two placeholder
    bullets back. The row keeps them as a JSON array."""
    make_user("ivan@test.local"); make_user("trener@test.local", is_trainer=True)
    one, _ = gym_examples()
    key, d = f"dvorana.{one}.points", list(copy.GYM_CARD_EXAMPLES[0]["points"])
    assert TestClient(app).post(f"/copy/{key}", data={"text": "x", "index": "0"}).status_code == 401
    assert client_for("ivan@test.local").post(f"/copy/{key}", data={"text": "x", "index": "0"}).status_code == 403

    t = client_for("trener@test.local")
    def post(**data):
        return t.post(f"/copy/{key}", data=data)

    r = post(text="  Male grupe   u Dubravi ", index="0")                    # edit one item
    first = "Male grupe u Dubravi"
    assert r.status_code == 200 and r.json() == {"ok": True, "items": [first, d[1], d[2]], "default": False}
    r = post(text="Četvrta stavka", index="3")                              # index == count appends
    assert r.json()["items"] == [first, d[1], d[2], "Četvrta stavka"]
    assert json.loads(db.gym_card(one).points) == r.json()["items"]         # the row's column, a JSON array
    page = TestClient(app).get("/").text                                    # everyone reads it...
    assert '<li><span class="t">Četvrta stavka</span></li>' in page and f'data-copy="{key}"' not in page
    page = t.get("/").text                                                  # ...the editor gets a span per item
    assert page.count(f'data-copy="{key}"') == 4
    assert f'<ul data-list="{key}" data-max="2000" data-max-items="12" data-label="Kartica 1: stavka">' in page

    r = post(text="", index="1")                                            # empty text removes the item
    left = [first, d[2], "Četvrta stavka"]
    assert r.json() == {"ok": True, "items": left, "default": False}
    assert post(text="").json()["items"] == left                            # no index: nothing to remove
    assert post(text="  ", index="3").json()["items"] == left               # nothing at n
    for bad in ({"text": "x"}, {"text": "x", "index": "9"}, {"text": "x", "index": "-1"}, {"text": "x", "index": "dva"}):
        assert post(**bad).status_code == 400, bad
    for n in range(3, 12):                                                  # up to twelve...
        assert post(text=f"Stavka {n}", index=str(n)).status_code == 200
    r = post(text="Trinaesta", index="12")                                  # ...and not one more
    assert r.status_code == 400 and r.json()["error"] == "Najviše 12 stavki."
    r = post(text="x" * 2001, index="0")
    assert r.status_code == 400 and r.json()["error"] == "Najviše 2000 znakova — ovo ih ima 2001."
    assert len(db.gym_card(one).point_items) == 12

    r = post(text="ignoriran", reset="1")                                   # Zadano: the new card's two bullets
    blank = list(copy.GYM_CARD_BLANK["points"])
    assert r.json() == {"ok": True, "items": blank, "default": True} and db.gym_card(one).point_items == blank
    for _ in blank:                                                         # an emptied list stays empty...
        post(text="", index="0")
    assert db.gym_card(one).points == "[]"
    dvorana = TestClient(app).get("/").text.split('id="dvorana"')[1].split('class="card offer')[1]
    assert "<ul>" not in dvorana and "Grupni treninzi u Dubravi." in dvorana   # ...and a visitor sees no bullets
    assert f'data-list="{key}"' in t.get("/").text                          # the editor can still add one
    assert db.copy_texts() == {}


def test_a_gym_card_is_switched_on_and_off_and_takes_nothing_else():
    make_user("ivan@test.local"); make_user("trener@test.local", is_trainer=True)
    one, _ = gym_examples()
    key = f"dvorana.{one}.show"
    assert TestClient(app).post(f"/copy/{key}", data={"text": "off"}).status_code == 401
    assert client_for("ivan@test.local").post(f"/copy/{key}", data={"text": "off"}).status_code == 403
    assert db.gym_card(one).shown is True

    t = client_for("trener@test.local")
    r = t.post(f"/copy/{key}", data={"text": "off"})                        # answered as a FlagSlot is
    assert r.status_code == 200 and r.json() == {"ok": True, "on": False, "default": False}
    assert db.gym_card(one).shown is False
    r = t.post(f"/copy/{key}", data={"text": "on"})
    assert r.json() == {"ok": True, "on": True, "default": False} and db.gym_card(one).shown is True
    for bad in ("maybe", "", " off", "OFF", "1"):                          # exactly "on" or "off"
        r = t.post(f"/copy/{key}", data={"text": bad})
        assert r.status_code == 400 and r.json() == {"ok": False, "error": "Nepoznata vrijednost."}, bad
    assert db.gym_card(one).shown is True                                   # a refused value changes nothing
    t.post(f"/copy/{key}", data={"text": "off"})                            # reset=1: on again
    r = t.post(f"/copy/{key}", data={"text": "off", "reset": "1"})
    assert r.json() == {"ok": True, "on": True, "default": True} and db.gym_card(one).shown is True
    assert f'class="ed-flag" data-copy="{key}" data-label="Kartica 1: prikazano"' in t.get("/").text
    assert db.copy_texts() == {}


ADD_GYM = '<form method="post" action="/dvorana/nova" class="ed-add-gym"><button type="submit" class="act">+ Dodaj karticu</button></form>'
DROP_GYM = '<button type="submit" aria-label="Obriši karticu">Obriši karticu</button></form>'


def test_the_editor_adds_gym_cards_up_to_eight_and_deletes_them():
    make_user("ivan@test.local"); uid = make_user("trener@test.local", is_trainer=True)
    for path in ("/dvorana/nova", "/dvorana/1/obrisi"):                    # a guest logs in first; a client may not
        r = TestClient(app).post(path, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/login", path
        assert client_for("ivan@test.local").post(path, follow_redirects=False).status_code == 403, path
    assert db.gym_cards(all=True) == []

    t = client_for("trener@test.local")                                     # none at all: the editor's section is
    gym = t.get("/").text.split('id="dvorana"')[1].split("</section>")[0]  # empty but for "+ Dodaj karticu"
    assert 'class="card offer' not in gym and ADD_GYM in gym
    assert 'id="dvorana"' not in TestClient(app).get("/").text             # a visitor gets nothing

    one, two = gym_examples()
    for _ in range(6):
        r = t.post("/dvorana/nova", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/#dvorana"
    cards = db.gym_cards(all=True)
    assert [g.position for g in cards] == list(range(1, 9)) and [g.id for g in cards[:2]] == [one, two]
    texts = {column: copy.GYM_CARD_BLANK[column] for column in copy.GYM_CARD_COLUMNS.values()}
    for g in cards[2:]:                                                     # the placeholders, shown, no plan
        assert {column: getattr(g, column) for column in texts} == texts
        assert g.point_items == list(copy.GYM_CARD_BLANK["points"]) and g.shown and g.plans == "" and g.plan_keys == []
        assert g.updated_by == uid
    assert TestClient(app).get("/").text.split('id="dvorana"')[1].count('class="card offer') == 8
    page = t.get("/").text
    assert ADD_GYM not in page and page.count(DROP_GYM) == 8                # full: no "+ Dodaj karticu"
    for n, g in enumerate(cards, start=1):                                  # each card's own, and its place in the bar
        assert f'<form method="post" action="/dvorana/{g.id}/obrisi" class="ed-gym-x">{DROP_GYM}' in page
        assert f'data-copy="dvorana.{g.id}.title" data-max="2000" data-label="Kartica {n}: naziv">' in page
    r = t.post("/dvorana/nova", follow_redirects=False)                     # a ninth is refused, and he is told
    assert r.status_code == 303 and r.headers["location"] == "/?error=Najvi%C5%A1e+8+kartica.#dvorana"
    assert len(db.gym_cards(all=True)) == 8
    assert '<span>Najviše 8 kartica.</span>' in t.get(r.headers["location"]).text

    assert client_for("ivan@test.local").post(f"/dvorana/{one}/obrisi", follow_redirects=False).status_code == 403
    assert db.gym_card(one) is not None
    r = t.post(f"/dvorana/{one}/obrisi", follow_redirects=False)            # Obriši karticu: the card goes,
    assert r.status_code == 303 and r.headers["location"] == "/#dvorana"   # Dvorana's as any other
    assert db.gym_card(one) is None and "Dvorana</span></h3>" not in TestClient(app).get("/").text
    r = t.post(f"/dvorana/{one}/obrisi", follow_redirects=False)            # gone already: nothing to do
    assert r.status_code == 303 and r.headers["location"] == "/#dvorana" and len(db.gym_cards(all=True)) == 7
    assert ADD_GYM in t.get("/").text                                       # room again,
    t.post("/dvorana/nova")                                                 # and a new card comes last
    assert [g.position for g in db.gym_cards(all=True)] == list(range(2, 10))


def test_two_quick_gym_adds_never_pass_the_cap():
    """Eight is the cap even when taps race, as for the announcements: with
    six cards, six adds at once land two (the count and the next position
    are read under a lock), and no position is taken twice."""
    for _ in range(6):
        db.add_gym_card(None)
    landed = []
    threads = [threading.Thread(target=lambda: landed.append(db.add_gym_card(None) is not None)) for _ in range(6)]
    for th in threads: th.start()
    for th in threads: th.join()
    assert sorted(landed) == [False] * 4 + [True] * 2
    assert [g.position for g in db.gym_cards(all=True)] == list(range(1, 9))


def test_the_migration_turns_the_two_gym_slots_into_rows():
    """78d539161185: the offer.dvorana.* / offer.individualno.* rows of
    site_copy become the first two gym cards, what was edited where it was
    (on prod the gym owner had retyped Dvorana's title, "Grupa", and its
    first bullet: they must survive), else the old defaults (its own copy,
    which must agree with copy.GYM_CARD_EXAMPLES), each with its plans; the
    folded rows gone, the rest kept. And back, only what differs from the
    defaults."""
    mig = _migration("78d539161185_gym_cards.py"); uid = make_user("trener@test.local", is_trainer=True)
    with db.engine.begin() as conn:                                         # nobody edited them: the two examples
        mig.fold_gym(conn)
    cards = db.gym_cards()
    then = [dict(example) for example in copy.GYM_CARD_EXAMPLES]            # (its old name for kineziterapija,
    then[1]["points"] = tuple(x.replace("Kineziterapija", "Rehabilitacija") for x in then[1]["points"])   # until 1.12.2026,
    then[0]["points"] = tuple(x.replace(copy.GROUP_TOKEN, "8") for x in then[0]["points"])    # and the group's size typed)
    assert [gym_texts(g.id) for g in cards] == then
    assert [(g.position, g.shown, g.updated_by) for g in cards] == [(1, True, None), (2, True, None)]
    with db.engine.begin() as conn:                                         # and back: nothing differs, no row
        mig.unfold_gym(conn)
    assert db.copy_texts() == {}
    for g in cards:
        db.delete_gym_card(g.id)

    bullets = ["Male grupe do 10 polaznika", "8, 12 ili 16 treninga mjesečno", "Termin rezerviraš u aplikaciji"]
    for key, text in [("offer.dvorana.title", "Grupa"), ("offer.dvorana.points", json.dumps(bullets, ensure_ascii=False)),
                      ("offer.individualno.year_price", "1200"), ("offer.individualno.points", "nije lista"),
                      ("hero.kicker", "Ostaje kakav jest.")]:
        db.set_copy(key, text, uid)
    with db.engine.begin() as conn:
        mig.fold_gym(conn)
    dvorana, individualno = db.gym_cards(all=True)
    assert gym_texts(dvorana.id) == {**copy.GYM_CARD_EXAMPLES[0], "title": "Grupa", "points": tuple(bullets)}
    assert (dvorana.position, dvorana.shown, dvorana.updated_by) == (1, True, uid)
    assert gym_texts(individualno.id) == {**then[1], "year_price": "1200"}   # a list it cannot read: the defaults
    assert db.copy_texts() == {"hero.kicker": "Ostaje kakav jest."}         # the folded rows gone, the rest kept
    page = TestClient(app).get("/").text                                    # and the page reads the rows
    assert '<h3><span class="t">Grupa</span></h3>' in page and '<span class="t">Male grupe do 10 polaznika</span>' in page

    with db.engine.begin() as conn:                                         # the way back: what differs from the defaults
        mig.unfold_gym(conn)
    assert db.copy_texts() == {"hero.kicker": "Ostaje kakav jest.", "offer.dvorana.title": "Grupa",
                               "offer.dvorana.points": json.dumps(bullets, ensure_ascii=False),
                               "offer.individualno.year_price": "1200"}


def test_the_migration_folds_the_old_bullet_slots_into_lists():
    mig = _migration("1b09c249c2c6_offer_points_lists.py"); uid = make_user("trener@test.local", is_trainer=True)
    for key, text in [("offer.online.p1", "Prva"), ("offer.online.p2", "Druga"), ("offer.online.p3", "Treća"),
                      ("offer.individualno.p2", "U paru"),             # only the middle one edited
                      ("hero.kicker", "Ostaje kakav jest.")]:
        db.set_copy(key, text, uid)
    with db.engine.begin() as conn:
        mig.fold_points(conn)
    texts = db.copy_texts()
    assert json.loads(texts["offer.online.points"]) == ["Prva", "Druga", "Treća"]
    # the bullets nobody edited come back as the old defaults, in their places
    assert json.loads(texts["offer.individualno.points"]) == ["Rad 1:1, po dogovoru", "U paru", "Rehabilitacija"]
    assert "offer.dvorana.points" not in texts                              # never edited: no row, new defaults
    assert not [k for k in texts if re.fullmatch(r"offer\.\w+\.p\d", k)]   # the old rows are gone
    assert texts["hero.kicker"] == "Ostaje kakav jest."
    page = TestClient(app).get("/").text                                    # and the page reads them (the gym's
    assert "Treća" in page                                                  # lists: rows since 78d539161185)

    with db.engine.begin() as conn:                                         # the way back
        mig.split_points(conn)
    texts = db.copy_texts()
    assert [texts[f"offer.online.p{n}"] for n in (1, 2, 3)] == ["Prva", "Druga", "Treća"]
    assert texts["offer.individualno.p2"] == "U paru" and not [k for k in texts if k.endswith(".points")]


TIER_ADDONS = ("offer.online.addon", "offer.online2.addon", "offer.online3.addon")


def test_the_migration_folds_the_hours_into_rows_and_the_addon_into_each_tier():
    """1a7c144b582a: the six info.hours.* rows of site_copy become one
    info.hours.rows row holding the three rows as the site showed them: on
    prod the gym owner had retyped "pon - pet", "07:00 – 21:00" and
    "konzultacije po dogovoru", and they must come through; the cells nobody
    edited are the old defaults (its own copy, which must agree with
    copy.py's), and who touched the hours last, and when, is the latest of
    the six. An edited offer.addon becomes every tier's word: rows no
    page reads since the tiers' MojiMakrosi line went (21.10.2026), their
    keys out of the registry. Nothing edited: nothing written. The old
    rows go, the rest stays. And back, only what differs from the
    defaults."""
    mig = _migration("1a7c144b582a_hours_rows.py")
    uid = make_user("trener@test.local", is_trainer=True); other = make_user("ivan@test.local")
    assert [list(row) for row in mig.OLD_HOURS] == [list(row) for row in copy.SLOTS[HOURS].default]
    assert mig.OLD_ADDON == "MojiMakrosi prehrana" and mig.TIER_ADDONS == TIER_ADDONS   # offer.addon's old default
    assert not set(TIER_ADDONS) & set(copy.SLOTS)                           # out of the registry since 21.10.2026
    with db.engine.begin() as conn:                                         # nobody edited them: nothing to fold,
        mig.fold_hours(conn); mig.fold_addon(conn)
    with db.engine.begin() as conn:                                         # nor to unfold
        mig.unfold_hours(conn); mig.unfold_addon(conn)
    assert db.copy_texts() == {}

    for key, text, by in [("info.hours.d1", "pon - pet", uid), ("offer.addon", "MM prehrana", uid),
                          ("info.hours.t1", "07:00 – 21:00", uid), ("hero.kicker", "Ostaje kakav jest.", uid),
                          ("info.hours.t2", "konzultacije po dogovoru", other)]:   # prod's three, the last by another
        db.set_copy(key, text, by)
    with db.session_scope() as s:
        last = s.get(SiteCopy, "info.hours.t2").updated_at
    with db.engine.begin() as conn:
        mig.fold_hours(conn); mig.fold_addon(conn)
    texts = db.copy_texts()
    assert json.loads(texts[HOURS]) == [["pon - pet", "07:00 – 21:00"], ["uto", "konzultacije po dogovoru"],
                                        ["sub · ned", "zatvoreno"]]
    assert [texts[key] for key in TIER_ADDONS] == ["MM prehrana"] * 3
    assert set(texts) == {HOURS, *TIER_ADDONS, "hero.kicker"}               # the old rows gone, the rest kept
    with db.session_scope() as s:                                           # the latest of the six
        assert (s.get(SiteCopy, HOURS).updated_at, s.get(SiteCopy, HOURS).updated_by) == (last, other)
    page = TestClient(app).get("/").text                                    # and the page reads them
    for days, time in json.loads(texts[HOURS]):
        assert f'<tr><td class="d"><span class="t">{days}</span></td><td><span class="t">{time}</span></td></tr>' in page
    assert "MM prehrana" not in page and 'class="addon"' not in page        # the tiers' rows: never read

    with db.engine.begin() as conn:                                         # the way back: what differs from the defaults
        mig.unfold_hours(conn); mig.unfold_addon(conn)
    assert db.copy_texts() == {"hero.kicker": "Ostaje kakav jest.", "info.hours.d1": "pon - pet",
                               "info.hours.t1": "07:00 – 21:00", "info.hours.t2": "konzultacije po dogovoru",
                               "offer.addon": "MM prehrana"}
    # best effort, as its docstring says: an emptied cell goes back as an
    # empty text, a removed row as its old default (three fixed rows)
    for key in ("offer.addon", "info.hours.d1", "info.hours.t1", "info.hours.t2"):
        db.reset_copy(key)
    db.set_copy(HOURS, copy.dump_rows([["pon - pet", ""], ["uto", "individualni termini"]]), uid)
    with db.engine.begin() as conn:
        mig.unfold_hours(conn); mig.unfold_addon(conn)
    assert db.copy_texts() == {"hero.kicker": "Ostaje kakav jest.", "info.hours.d1": "pon - pet", "info.hours.t1": ""}


def test_every_slot_is_on_a_page_and_only_editors_see_the_editor():
    """Every slot is on a page the editor opens, so none is out of his reach.
    It may be on more than one (18.10.2026): a price (price.<plan>.*)
    prints on the landing's card and on /moja-clanarina, one fact in both
    places, and a save updates every copy of it on the page it is made on.
    The add-on's amounts (addon.*) are on /moja-clanarina alone, the
    prehrana plan's hint, since the QMove tiers' line went (21.10.2026).
    The upitnik's words (upitnik.*, 26.10.2026) are on /upitnik, which the
    editor opens with no online plan of his own (tests/test_upitnik.py),
    around its questions (rows since 26.10.2026, seeded here as the
    migration leaves them: a part's heading prints on its questions' steps).
    The guide's (vodic.*, 29.10.2026) are on /upitnik, its first screen,
    and on /vodic, both: one partial (_vodic.html), one slot per text.
    A list, a switch and a photo keep their shape on each page they are
    on; a visitor and a client get no editor markup, the announcements'
    and the gym's cards' (rows, not slots) included. Since 25.11.2026
    /tekstovi carries every plain slot's span (plan.online.name too, which
    heads a member's own online card alone and was on no page the editor
    opened until then), but since 30.11.2026 the card payments' while those
    are off (copy.CARD_TEXTS: no page prints one then); that each new text prints on its own page is
    test_an_edited_member_text_shows_where_it_is_printed's, and that no
    slot is left unprinted tests/test_copy_rule.py's."""
    make_user("ivan@test.local", plans=("grupni",)); make_user("trener@test.local", is_trainer=True)
    examples(); gym_examples(); upitnik_examples()
    # a price's bazna cijena prints once the price holds a number (23.11.2026):
    # the prices that start as "na upit" get one, so their bases are in reach
    for price in copy.BASE_OF:
        if not any(ch.isdigit() for ch in copy.SLOTS[price].default):
            db.set_copy(price, "100", None)
    t = client_for("trener@test.local"); seen: dict[str, list[str]] = {}
    for path in PAGES:
        page = t.get(path).text
        assert 'id="copyToggle"' in page, path
        for key, slot in copy.SLOTS.items():
            # an empty list (the extra lines' default) has no item to carry
            # data-copy: the editor's <ul data-list> is what is on the page
            if f'data-copy="{key}"' in page or f'data-list="{key}"' in page:
                seen.setdefault(key, []).append(path)
                if isinstance(slot, copy.ListSlot):     # one list, an editable span per item
                    assert page.count(f'data-list="{key}"') == 1, key
                    assert page.count(f'data-copy="{key}"') == len(slot.default), key
                if isinstance(slot, copy.RowsSlot):     # one table, an editable span per cell
                    assert page.count(f'data-rows="{key}"') == 1, key
                    assert page.count(f'data-copy="{key}"') == 2 * len(slot.default), key
                if isinstance(slot, copy.FlagSlot):     # a switch: its toggle, once
                    assert page.count(f'data-copy="{key}"') == 1 and f'class="ed-flag" data-copy="{key}"' in page, key
                if isinstance(slot, copy.ImageSlot):    # a photo: its "Dodaj sliku", once (none is set here;
                    # with one, "Ukloni sliku" carries the key as well)
                    assert page.count(f'data-copy="{key}"') == 1 and f'class="ed-img" data-copy="{key}"' in page, key
    # plan.online.name heads a member's own online card alone since
    # 21.10.2026 ("Dodaj plan"'s online cards are the three QMove tiers,
    # named by their landing titles), and the editor holds no plans: it is
    # on /tekstovi since 25.11.2026, as every plain slot
    assert set(seen) == set(copy.SLOTS) - copy.CARD_TEXTS, f"slots on no page: {set(copy.SLOTS) - set(seen)}"
    # MojiMakrosi is on no card of Cjenik until it is connected (1.12.2026); a prehrana member's page has the amounts
    assert seen["addon.online"] == seen["addon.dvorana"] == ["/tekstovi"], seen["addon.online"]
    for c in (TestClient(app), client_for("ivan@test.local")):
        for path in PAGES:
            page = c.get(path).text
            if c.get(path, follow_redirects=False).status_code == 200:
                for mark in ("data-copy", "data-required", "copyToggle", "data-list", "data-rows", "data-part", 'class="ed-xc"',
                             'class="ed-x"', 'ed-add"', 'class="ed-flag"', "data-flag",
                             'class="ed-img"', "data-image", 'class="ed-ann-x"', 'class="ed-add-ann"', 'action="/aktualno/',
                             'class="ed-pills"', 'class="ed-gym-x"', 'class="ed-add-gym"', 'action="/dvorana/', "; --cols-edit:",
                             'class="q-ed', 'class="ed-q-x"', 'action="/upitnik/pitanje', 'form="q-', "data-url",
                             'class="q-sum"', 'class="q-add"', " data-opt>"):
                    assert mark not in page, (path, mark)


# ---------- the reference prices ----------

# The reference table as app.py held it until 18.10.2026, when it became the
# price slots' defaults (copy.REFERENCE_PRICES): what the site said before
# anyone edited a price, an amount and a unit per plan. Less the notes:
# prehrana's ("3 € uz dvoranu, 5 € uz online") left the registry the same
# day (its hint is the add-on's two amounts, the addon.* slots, so each is
# typed in one place), the others on 21.10.2026 (grupni's and
# rehabilitacija's are lines of their /moja-clanarina texts since).
SHOP = {
    "grupni": ("60–80", "/ paket"),
    "individualni": ("35", "/ trening"),
    "poluindividualni": ("25", "/ trening"),
    "rehabilitacija": ("50", "/ terapija"),   # kineziterapija and the reformer: not the shop's,
    "reformer": ("40", "/ trening"),          # the gym owner's price list of 1.12.2026
    "online": ("50", "/ mjesečno"),
    "prehrana": ("3", "/ mjesečno"),
}


def shown(html: str) -> str:
    """What a reader sees of some markup: tags dropped, entities read,
    whitespace (a non-breaking space too) collapsed."""
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html))).strip()


# the bazna cijena under a price (23.11.2026): read() and prices() read it

def read(markup: str) -> str:
    """Some markup as one line of reading: tags dropped where they stand (a
    base's "Bazna cijena na 10.9.2026.:" keeps its colon on its word), entities read,
    whitespace (a non-breaking space too) collapsed."""
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", "", markup))).strip()


def prices(markup: str) -> list[tuple[str, str, str | None]]:
    """Every price in some markup (a .price block), in order: its period
    ("" for none), its amount and unit as shown, and its base line as read,
    None without one."""
    out = []
    for period, body in re.findall(r'<div class="price"(?: data-period="(\w+)")?[^>]*>(.*?)</div>', markup, re.S):
        amount, mark, base = body.partition('<small class="base">')
        out.append((period, shown(amount), read(base.split("</small>")[0]) if mark else None))
    return out


def test_the_price_slots_start_as_the_shops_prices():
    """The reference prices are copy slots since 18.10.2026, plain texts the
    editor opens like any other: per plan an amount and a unit, for the
    gym's six plans a yearly amount and unit too (21.10.2026, "na upit"
    until typed; online's tiers have their landing cards'), and the
    MojiMakrosi add-on's amount beside online and beside the dvorana. Their
    defaults are the table the site printed before, so nothing says a
    different price until someone edits one. No plan has a note slot since
    21.10.2026 (prehrana's went on 18.10.2026). (The two readers in app.py
    this test also asked, reference_prices and addon_amounts, which no page
    called, went on 29.11.2026; the pages' own prices are the tests below.)"""
    assert set(SHOP) == set(PLAN_TYPES)
    for plan, parts in SHOP.items():
        yearly = ("na upit", "") if plan != "online" else ()
        for part, label, default in zip(("amount", "unit", "year_amount", "year_unit"),
                                        ("iznos", "jedinica", "godišnji iznos", "godišnja jedinica"), parts + yearly):
            slot = copy.SLOTS[f"price.{plan}.{part}"]
            assert type(slot) is copy.Slot and slot.max == copy.CAP, (plan, part)
            said = "kineziterapija" if plan == "rehabilitacija" else plan     # (its key stayed, 1.12.2026)
            assert slot.default == default and slot.label == f"Cijena · {said}: {label}", (plan, part)
            assert slot.required is part.endswith("amount"), (plan, part)    # a number: never left empty
        assert f"price.{plan}.note" not in copy.SLOTS, plan
    assert not [key for key in copy.SLOTS if key.startswith("price.online.year")]   # the tiers' are their cards'
    assert copy.SLOTS["addon.online"] == copy.Slot("5", copy.CAP, "MojiMakrosi dodatak uz online (€)", required=True)
    assert copy.SLOTS["addon.dvorana"] == copy.Slot("3", copy.CAP, "MojiMakrosi dodatak uz dvoranu (€)", required=True)


def card_on(page: str, key: str) -> str:
    """A plan's card on /moja-clanarina or on /cjenik, up to the next one
    or the section's end."""
    start = page.rindex("<", 0, page.index(f'id="plan-{key}"'))
    ends = [page.find(m, page.index(">", start)) for m in ('id="plan-', '<div class="card plan', 'class="mc-sec"',
                                                           'class="cj-notes"', "</main>")]
    return page[start:min(i for i in ends if i > 0)]


def test_an_edited_price_shows_on_the_landing_and_on_moja_clanarina():
    """The gym owner retypes a price in place and it shows, as typed with
    " €" after it, wherever that plan's price does: QMove START's card on the
    landing and the online plan's card on /moja-clanarina, and the same for
    a gym card that stands for a plan (a row since 20.10.2026): Dvorana's
    price is grupni's slot, the one /moja-clanarina's grupni card prints.
    The dvorana add-on's amount is in the prehrana plan's hint on
    /moja-clanarina alone (one slot, no number of its own there): on no
    landing card, where none carries an add-on line since 21.10.2026 (the
    gym's since 20.10.2026), nor on Cjenik since 1.12.2026.
    Individualno's line reads the two other plans' slots. "Zadano" brings
    the shop's number back and leaves no row."""
    make_user("ivan@test.local", plans=("online",)); make_user("trener@test.local", is_trainer=True)
    gym_examples()
    t = client_for("trener@test.local")
    for key, text in (("price.online.amount", "45"), ("addon.dvorana", "4"), ("price.grupni.amount", "65"),
                      ("price.poluindividualni.amount", "28"), ("price.rehabilitacija.unit", "/ dolazak")):
        assert t.post(f"/copy/{key}", data={"text": text}).json() == {"ok": True, "text": text, "default": False}, key

    page = TestClient(app).get("/").text                                    # a visitor's landing
    offer, gym = page.split('id="usluge"')[1].split('id="dvorana"')
    start = offer.split('class="card offer')[1]
    assert "45 € / mjesečno" in shown(start)
    assert 'class="addon"' not in offer and '+<span class="t">5</span>' not in offer   # nor the tiers (21.10.2026)
    dvorana, individualno = gym.split('class="card offer')[1:3]
    for c in (dvorana, individualno):                                      # no add-on line on the gym's cards
        assert 'class="addon"' not in c and '+<span class="t">4</span>' not in c
    assert ("u dvoje ili troje 28 € / trening (Bazna cijena na 10.9.2026.: 25 €) · kineziterapija 50 € / dolazak "
            "(Bazna cijena na 10.9.2026.: 50 €)") in read(individualno)               # a base stays as it was (23.11.2026)
    assert prices(dvorana)[0] == ("month", "65 € / paket", "Bazna cijena na 10.9.2026.: 60 / 70 / 80 €")   # the gym's plan card: grupni's
                                                                            # slot (its base as it was, 23.11.2026)
    mine = client_for("ivan@test.local").get("/moja-clanarina").text
    assert "Cijena 45 € / mjesečno" in shown(card_on(mine, "online"))
    mine = client_for("ivan@test.local").get("/cjenik").text                # Cjenik: the same slots
    assert prices(card_on(mine, "online"))[0] == ("month", "45 € / mjesečno", "Bazna cijena na 1.12.2026.: 50 €")
    assert prices(card_on(mine, "poluindividualni")) == [("", "28 € / trening", "Bazna cijena na 10.9.2026.: 25 €")]
    assert prices(card_on(mine, "rehabilitacija")) == [("", "50 € / dolazak", "Bazna cijena na 10.9.2026.: 50 €")]
    assert "MojiMakrosi" not in mine.split("<main")[1]                      # on none of its cards (1.12.2026)

    page = t.get("/").text                                                  # the editor gets them as slots
    start = page.split('id="usluge"')[1].split('class="card offer')[1]
    assert ('<b><span class="ed t" data-copy="price.online.amount" data-max="2000" '
            'data-label="Cijena · online: iznos" data-required>45</span> €</b>') in start
    dvorana, individualno = page.split('id="dvorana"')[1].split('class="card offer')[1:3]
    assert ('<b><span class="ed t" data-copy="price.grupni.amount" data-max="2000" '
            'data-label="Cijena · grupni: iznos" data-required>65</span> €</b>') in dvorana   # the same slot, his to open here
    for key in ("poluindividualni.amount", "poluindividualni.unit", "rehabilitacija.amount", "rehabilitacija.unit"):
        assert f'data-copy="price.{key}"' in individualno.split('class="price-note"')[1], key
    mc = t.get("/cjenik").text
    assert 'data-copy="price.online.amount"' in mc and 'data-copy="price.poluindividualni.unit"' in mc
    assert 'data-copy="addon.' not in mc and "price.prehrana.note" not in mc

    r = t.post("/copy/price.online.amount", data={"reset": "1"})            # Zadano: the shop's 50, no row
    assert r.json() == {"ok": True, "text": "50", "default": True} and "price.online.amount" not in db.copy_texts()
    assert "50 € / mjesečno" in shown(TestClient(app).get("/").text.split('id="usluge"')[1].split('class="card offer')[1])


def test_the_words_around_a_price_are_free_text_and_the_number_its_own_slot():
    """20.10.2026 (the owner, of Individualno's line: "a third option where
    there is free text, but the number has to be input somewhere separately
    and if there is no input number, it falls back to the default"): the
    words before each price in the line are slots (price.<plan>.word), the
    number stays the plan's amount slot (on /moja-clanarina too), and an
    emptied amount is its default again on both pages."""
    make_user("ivan@test.local", plans=("online",)); make_user("trener@test.local", is_trainer=True)
    gym_examples()
    t = client_for("trener@test.local")

    def line(page: str) -> str:                     # Individualno's line, as a visitor reads it
        card = page.split('id="dvorana"')[1].split('class="card offer')[2]
        return read(card.split('<p class="price-note">')[1].split("</p>")[0])

    # each price with its bazna cijena in brackets since 23.11.2026
    assert line(TestClient(app).get("/").text) == ("u dvoje ili troje 25 € / trening (Bazna cijena na 10.9.2026.: 25 €) · "
                                                   "kineziterapija 50 € / terapija (Bazna cijena na 10.9.2026.: 50 €)")
    r = t.post("/copy/price.poluindividualni.word", data={"text": "  u   paru "})
    assert r.json() == {"ok": True, "text": "u paru", "default": False}
    assert t.post("/copy/price.rehabilitacija.word", data={"text": "rehab"}).json()["text"] == "rehab"
    assert t.post("/copy/price.poluindividualni.amount", data={"text": "28"}).json()["text"] == "28"
    page = TestClient(app).get("/").text
    assert line(page) == "u paru 28 € / trening (Bazna cijena na 10.9.2026.: 25 €) · rehab 50 € / terapija (Bazna cijena na 10.9.2026.: 50 €)"
    dvorana = page.split('id="dvorana"')[1].split('class="card offer')[1]  # its room copy follows the words
    assert '<p class="price-note room" aria-hidden="true"><span class="t">u paru</span>' in dvorana
    r = t.post("/copy/price.poluindividualni.amount", data={"text": " "})  # no number: the default comes back,
    assert r.json() == {"ok": True, "text": "25", "default": True}
    assert line(TestClient(app).get("/").text) == ("u paru 25 € / trening (Bazna cijena na 10.9.2026.: 25 €) · "
                                                   "rehab 50 € / terapija (Bazna cijena na 10.9.2026.: 50 €)")
    assert "Poluindividualni trening 25 € " in shown(card_on(client_for("ivan@test.local").get("/cjenik").text, "poluindividualni"))
    individualno = t.get("/").text.split('id="dvorana"')[1].split('class="card offer')[2]   # the editor's: slots
    assert ('<span class="ed t" data-copy="price.poluindividualni.word" data-max="2000" '
            'data-label="Cijena · poluindividualni: tekst ispred iznosa">u paru</span>') in individualno
    assert ('<span class="ed t" data-copy="price.rehabilitacija.word" data-max="2000" '
            'data-label="Cijena · kineziterapija: tekst ispred iznosa">rehab</span>') in individualno
    t.post("/copy/price.poluindividualni.word", data={"reset": "1"})       # Zadano: the shipped words
    assert line(TestClient(app).get("/").text).startswith("u dvoje ili troje 25 € / trening (Bazna cijena na 10.9.2026.: 25 €) · rehab")


# ---------- one number, one slot, on both pages (21.10.2026) ----------

def price_line(card: str, period: str) -> str:
    """A card's monthly or yearly price line (data-period), as a reader
    sees it: on the landing's cards and /moja-clanarina's alike. The base
    line under it (23.11.2026) is not the price's: prices() reads both."""
    body = re.search(rf'<div class="price" data-period="{period}"[^>]*>(.*?)</div>', card, re.S).group(1)
    return shown(body.split('<small class="base">')[0])


def test_one_number_is_one_slot_on_the_landing_and_on_moja_clanarina():
    """21.10.2026 (the owner: "every tab is one big text cell except the
    number i.e. price which is connected to the front page"): Cjenik prints
    the landing's own price slots, so an edit made on either page shows on
    both. A gym plan's yearly price is a slot of its own,
    price.<plan>.year_amount / .year_unit ("na upit" until typed), on the
    landing's gym card the plan prices (Dvorana's is grupni's), " €" after a
    number; Cjenik prints none of the gym's since 1.12.2026, for every one
    is "na upit". A QMove tier's prices are its landing card's (PRO's monthly
    offer.online2.price / .unit), printed as typed on both. A yearly amount is a number: emptied,
    its default comes back on both pages. A gym card that stands for no
    plan keeps its row's yearly price (tests/test_booking.py)."""
    make_user("trener@test.local", is_trainer=True); make_user("sara@test.local")
    gym_examples()
    t = client_for("trener@test.local")
    for key, text in (("price.grupni.year_amount", "600"), ("price.grupni.year_unit", "/ godišnje"),
                      ("offer.online2.price", "60 €"), ("offer.online2.unit", "/ mjesečno")):
        r = t.post(f"/copy/{key}", data={"text": text}).json()             # (a first number: its base too, "also")
        assert (r["ok"], r["text"], r["default"]) == (True, text, False), key

    def seen() -> tuple[str, str, str]:
        """Dvorana's yearly line and PRO's monthly one on the landing, then PRO's on /cjenik."""
        landing, mc = TestClient(app).get("/").text, client_for("sara@test.local").get("/cjenik").text
        dvorana = landing.split('id="dvorana"')[1].split('class="card offer')[1]
        return price_line(dvorana, "year"), price_line(tier_cards(landing)[1], "month"), prices(card_on(mc, "online-pro"))[0][1]

    assert seen() == ("600 € / godišnje", "60 € / mjesečno", "60 € / mjesečno")
    individualno = TestClient(app).get("/").text.split('id="dvorana"')[1].split('class="card offer')[2]
    assert price_line(individualno, "year") == "na upit"                    # individualni's, untouched
    page, mc = t.get("/").text, t.get("/cjenik").text                       # the editor's: the same slots
    assert ('<span class="ed t" data-copy="price.grupni.year_amount" data-max="2000" '
            'data-label="Cijena · grupni: godišnji iznos" data-required>600</span> €') in page
    assert 'data-copy="price.grupni.year_unit"' in page and "year_amount" not in mc
    assert 'data-copy="offer.online2.price"' in page and 'data-copy="offer.online2.price"' in mc
    r = t.post("/copy/price.grupni.year_amount", data={"text": "  "})     # a number: emptied, its default
    assert r.json() == {"ok": True, "text": "na upit", "default": True} and "price.grupni.year_amount" not in db.copy_texts()
    assert seen() == ("na upit / godišnje", "60 € / mjesečno", "60 € / mjesečno")   # no sign after "na upit"


# ---------- an emptied text stays empty, but a number (20.10.2026) ----------

def tier_cards(page: str) -> list[str]:
    """The landing's three QMove cards (#usluge), START, PRO, ELITE."""
    return page.split('id="usluge"')[1].split('id="dvorana"')[0].split('class="card offer')[1:]


def test_an_emptied_text_stays_empty_and_only_a_number_gets_its_default_back():
    """20.10.2026 (the owner, of Individualno's "/ tretman": "I still cant
    delete the 'tretman' cell"; earlier that day: "once he removes the
    text, the text box and the space it occupies gets removed", and of the
    numbers: "if there is no input number, it falls back to the default").
    An emptied optional slot is a row whose text is "", "default": false,
    and a page prints nothing for it, nor the space or the box around it:
    Individualno's unit and the space before it, its word, START's unit
    span; on /moja-clanarina an emptied unit prints nothing either
    (_plan_price.html). Zadano (reset=1) brings the default back, no row.
    A required slot, a number (every price.<plan>.amount and, since
    21.10.2026, every gym plan's .year_amount, addon.online, addon.dvorana),
    emptied, is its default again, as every text was before; the editor's
    span says which it is (data-required). Since 25.11.2026 the karton's
    controls' words are required too (its headings, buttons, links,
    labels, <summary> texts, table headers and confirms' texts: none can be
    left blank; the karton's tests below), and so are every other member
    page's (the same day: theirs and a caption before a value; NEW, below),
    and since 26.11.2026 the gym training's (gym.*, its controls' words and
    the caption before the window's end; GYM_OPTIONAL the rest)."""
    make_user("ivan@test.local", plans=("rehabilitacija",)); make_user("trener@test.local", is_trainer=True)
    gym_examples()
    t = client_for("trener@test.local")
    assert {k for k, s in copy.SLOTS.items() if isinstance(s, copy.Slot) and s.required} == {
        *(f"price.{plan}.amount" for plan in PLAN_TYPES),
        *(f"price.{plan}.year_amount" for plan in PLAN_TYPES if plan != "online"), "addon.online", "addon.dvorana",
        "cjenik.title", "cjenik.mine", "cjenik.how", "cjenik.how_plans", "cjenik.how_other", "cjenik.how_contact",
        *(k for k in copy.SLOTS if k.startswith("cjenik.h.")),                 # Cjenik's (1.12.2026), its pakets'
        *(f"cjenik.grupni{n}.price" for n in (8, 12, 16)),                     # prices among them
        *copy.BASE_OF.values(), "price.base_label", "price.base_label_online",   # the bazna cijena's (23.11.2026)
        *(k for k in copy.SLOTS if k.startswith("karton.") and k not in KARTON_OPTIONAL),   # the karton's (25.11.2026)
        *(k for k in NEW if k not in NEW_OPTIONAL),                                # every member page's (25.11.2026)
        *(k for k in copy.SLOTS if k.startswith(GYM_PREFIXES) and k not in GYM_OPTIONAL),   # the gym training's (26.11.2026)
        *(k for k in copy.SLOTS if k.startswith(PAY_PREFIXES) and k not in PAY_OPTIONAL),   # paying's (30.11.2026)
        # 3.12.2026: the step before the questionnaire's title, and the chat's
        # controls and its fixed words (its lead, its empty line and its
        # placeholder are no control's words; since 5.12.2026 nor the
        # automatic reply, whose emptied text sends none)
        "upitnik.spol.title",
        # 6.12.2026: the links to the legal pages (the sign-up's are NEW's)
        "footer.terms", "footer.privacy", "upitnik.privacy_a", "upitnik.privacy_link",
        *(k for k in copy.SLOTS if k.startswith("poruke.")
          and k not in ("poruke.lead", "poruke.empty", "poruke.placeholder", "poruke.away")),
        # 17.12.2026: the gym tablet's refusal, a failed save's sentence (its
        # picker's sentence, its empty lines and the osvrt's place are not)
        "tablet.refused"}
    assert copy.clean("") == "" and copy.clean(" \n\t \n ") == ""             # what an emptied text stores

    def line(page: str) -> str:                     # Individualno's line, its markup
        card = page.split('id="dvorana"')[1].split('class="card offer')[2]
        return card.split('<p class="price-note">')[1].split("</p>")[0]

    optional = ("price.rehabilitacija.unit", "price.poluindividualni.word", "price.online.unit")
    for key in optional:
        assert not copy.SLOTS[key].required, key
        r = t.post(f"/copy/{key}", data={"text": " \n "})
        assert r.json() == {"ok": True, "text": "", "default": False}, key
    assert db.copy_texts() == dict.fromkeys(optional, "")                     # rows whose text is ""
    page = TestClient(app).get("/").text
    note = line(page)
    assert read(note) == "25 € / trening (Bazna cijena na 10.9.2026.: 25 €) · kineziterapija 50 € (Bazna cijena na 10.9.2026.: 50 €)"   # no word, no unit
    assert note.startswith(' <span class="whole">')                           # nothing before the first price but
                                                                               # a space at the line's start (never shown)
    assert note.endswith('<span class="t">50</span>&nbsp;€</span>'          # nothing after the €, no space;
                         ' <span class="base-paren">(<span class="t">Bazna cijena na 10.9.2026.</span>: <span class="t">50</span>&nbsp;€)</span>')   # its base
    start = tier_cards(page)[0]
    assert '<div class="price" data-period="month" hidden><b><span class="t">50</span> €</b><small class="base">' in start   # no unit span
    mine = client_for("ivan@test.local").get("/moja-clanarina").text           # _plan_price.html copes
    assert '<div class="price"><span class="t">50</span> € <small></small><small class="base">' in card_on(mine, "rehabilitacija")

    editor = t.get("/").text                                                   # the editor keeps an empty box
    assert ('<span class="unit">&nbsp;<span class="ed t" data-copy="price.rehabilitacija.unit" data-max="2000" '
            'data-label="Cijena · kineziterapija: jedinica"></span></span>') in line(editor)
    assert ('<span class="ed t" data-copy="price.rehabilitacija.amount" data-max="2000" '
            'data-label="Cijena · kineziterapija: iznos" data-required>50</span>') in line(editor)
    assert ('<span><span class="ed t" data-copy="price.online.unit" data-max="2000" '
            'data-label="Cijena · online: jedinica"></span></span><small class="base">') in tier_cards(editor)[0]

    for key in optional:                                                       # Zadano: the default, no row
        r = t.post(f"/copy/{key}", data={"text": "ignoriran", "reset": "1"})
        assert r.json() == {"ok": True, "text": copy.SLOTS[key].default, "default": True}, key
    assert db.copy_texts() == {}
    assert read(line(TestClient(app).get("/").text)) == ("u dvoje ili troje 25 € / trening (Bazna cijena na 10.9.2026.: 25 €) · "
                                                         "kineziterapija 50 € / terapija (Bazna cijena na 10.9.2026.: 50 €)")

    for key, default in (("price.rehabilitacija.amount", "50"), ("addon.online", "5")):   # a number: emptied,
        assert t.post(f"/copy/{key}", data={"text": "40"}).json()["text"] == "40", key     # its default again
        r = t.post(f"/copy/{key}", data={"text": "  "})
        assert r.json() == {"ok": True, "text": default, "default": True} and key not in db.copy_texts(), key


def test_an_emptied_row_text_stays_empty_and_takes_its_shape_along():
    """The rows' texts the same way (20.10.2026). Emptied, an
    announcement's text is stored as "", and a visitor gets no chip for an
    empty tag, no when line for an empty when, no paragraph for an empty
    text and no link for an empty cta (its title's h2 stays: empty, it
    takes no room); the editor keeps each piece with an empty .ed in it, a
    box to click in edit mode (outside it the landing's CSS hides it).
    A gym card's emptied lead keeps its <p class="lead"> for a visitor
    (its min-height keeps the lists level), with nothing in it. Zadano
    brings a placeholder back."""
    make_user("trener@test.local", is_trainer=True)
    _, two = examples(); dvorana, _ = gym_examples()
    t = client_for("trener@test.local")
    for field in ("tag", "when", "text", "cta"):
        r = t.post(f"/copy/aktualno.{two}.{field}", data={"text": " "})
        assert r.json() == {"ok": True, "text": "", "default": False}, field

    def cards(page: str) -> list[str]:              # the announcements, in order
        return page.split('id="aktualno"')[1].split('class="dots"')[0].split('<article class="card event')[1:]

    first, second = cards(TestClient(app).get("/").text)
    for piece in ('<span class="tag">', '<p class="when">', '<p class="text">',
                  '<div class="foot"><a class="act" href="/#kontakt">'):
        assert piece in first and piece not in second, piece                # the first keeps its own
    assert '<div class="head"><h2><span class="t">Pilates za cure</span></h2></div>' in second
    assert "<a " not in second and "Javi nam se" not in second
    editor = cards(t.get("/").text)[1]                                      # the editor: every piece, empty
    for field, word in (("tag", "oznaka"), ("when", "termin"), ("text", "tekst"), ("cta", "gumb")):
        assert f'data-copy="aktualno.{two}.{field}" data-max="2000" data-label="Najava 2: {word}"></span>' in editor, field
    assert f'<div class="foot"><a class="act" href="/#kontakt"><span class="ed t" data-copy="aktualno.{two}.cta"' in editor
    r = t.post(f"/copy/aktualno.{two}.cta", data={"reset": "1"})            # Zadano: the placeholder, the link back
    assert r.json() == {"ok": True, "text": "Javi nam se", "default": True}
    assert '<a class="act" href="/#kontakt"><span class="t">Javi nam se</span></a>' in cards(TestClient(app).get("/").text)[1]

    r = t.post(f"/copy/dvorana.{dvorana}.lead", data={"text": ""})           # a gym card's lead
    assert r.json() == {"ok": True, "text": "", "default": False} and db.gym_card(dvorana).lead == ""
    card = TestClient(app).get("/").text.split('id="dvorana"')[1].split('class="card offer')[1]
    assert '<p class="lead"></p>' in card and "Grupni treninzi u Dubravi." not in card
    card = t.get("/").text.split('id="dvorana"')[1].split('class="card offer')[1]
    assert (f'<p class="lead"><span class="ed t" data-copy="dvorana.{dvorana}.lead" data-max="2000" '
            'data-label="Kartica 1: podnaslov"></span></p>') in card


# ---------- no MojiMakrosi line on the QMove tiers (21.10.2026) ----------

def test_the_qmove_tiers_print_no_mojimakrosi_line():
    """21.10.2026 (the owner, of PRO's "+5", which came back whenever its
    words were emptied: "lets leave out the moji makrosi out of here
    completely"): the three QMove cards print no add-on line, for a guest,
    a member or the editor, as the gym's cards print none since 20.10.2026.
    The tiers' words and switches left the registry (offer.online*.addon /
    .addon_unit / .addon_on) and POST /copy/{key} knows them no more; a
    row one of them left in site_copy is never read (no migration). The
    amounts stay slots, the prehrana plan's hint on /moja-clanarina:
    "3 € uz dvoranu, 5 € uz online"."""
    make_user("ivan@test.local", plans=("online",)); make_user("trener@test.local", is_trainer=True)
    gone = [f"{slot}.{part}" for slot in ("offer.online", "offer.online2", "offer.online3")
            for part in ("addon", "addon_unit", "addon_on")]
    assert not set(gone) & set(copy.SLOTS) and {"addon.online", "addon.dvorana"} <= set(copy.SLOTS)

    def usluge(page: str) -> str:                   # the tiers' section, its markup
        return page.split('id="usluge"')[1].split("</section>")[0]

    def read(html: str) -> str:                     # as a reader sees it, the tags dropped without a space
        return " ".join(unescape(re.sub(r"<[^>]+>", "", html)).split())

    t = client_for("trener@test.local")
    for key in gone:                                # the editor saves none of them any more
        r = t.post(f"/copy/{key}", data={"text": "off" if key.endswith("_on") else "MojiMakrosi"})
        assert r.status_code == 404 and r.json() == {"ok": False, "error": "Nepoznat tekst."}, key
    visitors = (("a guest", TestClient(app)), ("ivan", client_for("ivan@test.local")))
    before = {who: usluge(c.get("/").text) for who, c in visitors}
    for who, offer in before.items():
        assert offer.count('class="card offer') == 3, who
        assert "MojiMakrosi" not in offer and "+5" not in read(offer) and 'class="addon' not in offer, who
    editor = usluge(t.get("/").text)
    assert "MojiMakrosi" not in editor and 'data-copy="addon.' not in editor and ".addon" not in editor
    for key in gone:                                # rows the removed keys left behind (prod's, say): never read
        db.set_copy(key, "off" if key.endswith("_on") else "MojiMakrosi +5", None)
    assert {who: usluge(c.get("/").text) for who, c in visitors} == before
    for c in (TestClient(app), client_for("ivan@test.local"), t):   # nor Cjenik since 1.12.2026, whatever rows are left
        main = c.get("/cjenik").text.split("<main")[1]
        assert "MojiMakrosi" not in main and "addon" not in main


# ---------- the extra lines (20.10.2026) ----------
#
# The owner: "Can we also create a functionality to add text cells?", and
# of the proposal he approved ("+ Dodaj tekst" under every card's bullets,
# in the contact block and under the headline): "It doesnt change anything
# with the current design right? Only if someone actually adds the text
# does it change, right?" A list whose default is empty, printed as plain
# lines (c.lines: the bullets' markup, the <ul> classed .lines).

EXTRA = {"hero.extra": "Naslovnica: dodatni tekst", "offer.online.extra": "Online 1: dodatni tekst",
         "offer.online2.extra": "Online 2: dodatni tekst", "offer.online3.extra": "Online 3: dodatni tekst",
         "info.hours.extra": "Radno vrijeme: dodatni tekst", "info.contact.extra": "Kontakt: dodatni tekst"}
ADD_LINE = '<button type="button" class="act ed-add">+ Dodaj tekst</button>'


def test_the_extra_lines_are_lists_that_start_empty():
    """Six list slots whose default is empty, at the places the owner
    approved: under the headline, under each QMove tier's bullets, under
    the hours and under the contact rows; and a gym card's own, its row's
    extra column (copy.GYM_CARD_SLOTS["extra"]), which a new card and the
    seed's two start without. Each has every list's caps: 12 lines of 2000
    characters."""
    assert {key: slot for key, slot in copy.SLOTS.items() if key.endswith(".extra")} == {
        key: copy.ListSlot((), 12, 2000, label) for key, label in EXTRA.items()}
    assert copy.GYM_CARD_SLOTS["extra"] == copy.ListSlot((), 12, 2000, "dodatni tekst")
    assert copy.GYM_CARD_BLANK["extra"] == () and [e["extra"] for e in copy.GYM_CARD_EXAMPLES] == [(), ()]
    one, _ = gym_examples()
    for card_id in (one, db.add_gym_card(None).id):                         # the seed's and a new one
        g = db.gym_card(card_id)
        assert (g.extra, g.extra_items, g.list_items("extra")) == ("[]", [], [])
    with pytest.raises(ValueError):                                         # a list's setter takes a list's column only
        db.set_gym_card_list(one, "title", ["x"], None)


def test_with_no_extra_line_a_visitor_gets_none_and_the_editor_an_empty_list():
    """Until a line exists a visitor's landing carries no trace of the
    extra lines: no <ul class="lines">, no "+ Dodaj tekst", no list's key
    (a guest, a member). The editor gets each list in its place, empty,
    and its "+ Dodaj tekst" after it; outside edit mode neither takes
    room: the button is an .ed-add, which base.html hides outside
    body.editing, as the bullets' "+ Dodaj stavku", and an empty ul.lines
    is not displayed (landing.html). The browser walk measures that."""
    make_user("ivan@test.local", plans=("online",)); make_user("trener@test.local", is_trainer=True)
    one, two = gym_examples()
    for c in (TestClient(app), client_for("ivan@test.local")):
        page = c.get("/").text
        assert 'class="lines"' not in page and "+ Dodaj tekst</button>" not in page and '.extra"' not in page
    page = client_for("trener@test.local").get("/").text
    lists = {**EXTRA, f"dvorana.{one}.extra": "Kartica 1: dodatni tekst", f"dvorana.{two}.extra": "Kartica 2: dodatni tekst"}
    for key, label in lists.items():                                        # empty, the button after it
        assert re.search(rf'<ul class="lines" data-list="{re.escape(key)}" data-max="2000" data-max-items="12" '
                         rf'data-label="{re.escape(label)}">\s*</ul>\s*{re.escape(ADD_LINE)}', page), key
    assert page.count(ADD_LINE) == len(lists) == 8
    assert ".ed-x, .ed-add { display: none; }" in page                      # no button outside edit mode (base.html)
    assert "ul.lines:not(:has(> li)) { display: none; }" in page            # and no room for an empty list (landing.html)


def test_an_extra_line_is_a_list_item_and_shows_in_its_place():
    """POST /copy/{key} takes an extra line as a list item: index n
    appends, an index replaces, an empty text removes, at most 12 lines of
    2000 characters; Zadano (reset=1) empties the list, its default (a
    slot's row goes, a gym card's column is "[]" again). Everyone reads a
    line in its place, in a <ul class="lines">: under the headline, before
    the announcements; under a tier's bullets and a gym card's, above the
    card's foot; under the hours' table; under the contact rows, before
    the social icons. The editor's is the list's markup, each line an .ed
    with its ✕."""
    make_user("ivan@test.local"); uid = make_user("trener@test.local", is_trainer=True)
    examples(); one, _ = gym_examples()                                     # the announcements and the gym's cards
    gym = f"dvorana.{one}.extra"
    assert TestClient(app).post("/copy/hero.extra", data={"text": "x", "index": "0"}).status_code == 401
    assert client_for("ivan@test.local").post(f"/copy/{gym}", data={"text": "x", "index": "0"}).status_code == 403

    t = client_for("trener@test.local")
    keys = ("offer.online2.extra", "hero.extra", "info.hours.extra", "info.contact.extra", gym)
    for key in keys:
        r = t.post(f"/copy/{key}", data={"text": f"  Prvi   red: {key} ", "index": "0"})   # n appends, cleaned
        assert r.status_code == 200 and r.json() == {"ok": True, "items": [f"Prvi red: {key}"], "default": False}, key
        r = t.post(f"/copy/{key}", data={"text": f"Drugi red: {key}", "index": "1"})
        assert r.json()["items"] == [f"Prvi red: {key}", f"Drugi red: {key}"], key
    assert json.loads(db.copy_texts()["hero.extra"]) == ["Prvi red: hero.extra", "Drugi red: hero.extra"]   # one row
    g = db.gym_card(one)                                                    # the card's own column
    assert json.loads(g.extra) == [f"Prvi red: {gym}", f"Drugi red: {gym}"] and g.updated_by == uid
    assert g.point_items == list(copy.GYM_CARD_EXAMPLES[0]["points"])      # its bullets untouched

    def after(where: str, mark: str, key: str) -> int:
        """Where key's two lines start, in order, in a <ul class="lines"> straight after mark."""
        at = where.index(f'{mark}<ul class="lines">')
        block = where[at:where.index("</ul>", at + len(mark))]
        assert block.index(f'<li><span class="t">Prvi red: {key}</span></li>') < block.index(f"Drugi red: {key}"), key
        return at

    page = TestClient(app).get("/").text                                    # a visitor's landing
    hero = page.split('<section class="hero">')[1]
    assert after(hero, "</h1>", "hero.extra") < hero.index('id="aktualno"')   # under the headline
    start, pro, elite = tier_cards(page)
    assert after(pro, "</ul>", "offer.online2.extra") < pro.index('<div class="foot">')   # under PRO's bullets
    assert 'class="lines"' not in start + elite                             # the other tiers: none
    dvorana = page.split('id="dvorana"')[1].split('class="card offer')[1]
    assert after(dvorana, "</ul>", gym) < dvorana.index('<div class="foot">')   # under a gym card's bullets
    kontakt = page.split('id="kontakt"')[1]
    after(kontakt, "</table>", "info.hours.extra")                          # under the hours
    assert after(kontakt, "</a>", "info.contact.extra") < kontakt.index('class="socials"')   # under the contact rows
    editor = tier_cards(t.get("/").text)[1]
    assert ('<ul class="lines" data-list="offer.online2.extra" data-max="2000" data-max-items="12" '
            'data-label="Online 2: dodatni tekst">') in editor
    assert ('<li><span class="ed t" data-copy="offer.online2.extra" data-index="1" data-max="2000" '
            'data-label="Online 2: dodatni tekst">Drugi red: offer.online2.extra</span><button type="button" '
            'class="ed-x" aria-label="Ukloni stavku 2">✕</button></li>') in editor

    r = t.post("/copy/hero.extra", data={"text": " \n ", "index": "0"})     # an empty text removes the line
    assert r.json() == {"ok": True, "items": ["Drugi red: hero.extra"], "default": False}
    r = t.post(f"/copy/{gym}", data={"text": "Prvi, iznova\ns prijelomom", "index": "0"})   # an index replaces
    assert r.json()["items"] == ["Prvi, iznova\ns prijelomom", f"Drugi red: {gym}"]
    for n in range(2, 12):                                                  # up to twelve...
        assert t.post(f"/copy/{gym}", data={"text": f"Red {n}", "index": str(n)}).status_code == 200
    r = t.post(f"/copy/{gym}", data={"text": "Trinaesti", "index": "12"})   # ...and not one more
    assert r.status_code == 400 and r.json()["error"] == "Najviše 12 stavki." and len(db.gym_card(one).extra_items) == 12
    r = t.post("/copy/info.contact.extra", data={"text": "x" * 2001, "index": "0"})
    assert r.status_code == 400 and r.json()["error"] == "Najviše 2000 znakova — ovo ih ima 2001."
    for key in keys:                                                        # Zadano: the default, no line at all
        r = t.post(f"/copy/{key}", data={"text": "ignoriran", "reset": "1"})
        assert r.json() == {"ok": True, "items": [], "default": True}, key
    assert db.copy_texts() == {} and db.gym_card(one).extra == "[]"
    assert 'class="lines"' not in TestClient(app).get("/").text             # the page as it was


def test_the_migration_gives_the_gym_cards_their_extra_lines_and_back():
    """c138157ff6bb adds gym_cards.extra: "[]" for every card already there
    (no lines, the page as it was), and for a row written without it. Run
    for real on qmt_test, as a database from before the revision is: the
    rows there, the column not. Downgrade drops the column."""
    mig = _migration("c138157ff6bb_gym_cards_extra.py")
    assert (mig.revision, mig.down_revision) == ("c138157ff6bb", "1a7c144b582a")
    gym_examples()
    with db.engine.begin() as conn:
        conn.execute(sa_text("ALTER TABLE gym_cards DROP COLUMN extra"))
    with db.engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        mig.upgrade()
    with db.engine.begin() as conn:
        conn.execute(sa_text("INSERT INTO gym_cards (position) VALUES (3)"))    # a row written without it
        rows = [tuple(r) for r in conn.execute(sa_text("SELECT position, extra FROM gym_cards ORDER BY position"))]
    assert rows == [(1, "[]"), (2, "[]"), (3, "[]")]
    assert [g.extra_items for g in db.gym_cards(all=True)] == [[], [], []]
    assert 'class="lines"' not in TestClient(app).get("/").text             # the page reads them: no line
    with db.engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        mig.downgrade()
    assert "extra" not in {c["name"] for c in sa_inspect(db.engine).get_columns("gym_cards")}


def test_the_migration_makes_each_plan_card_one_text_and_carries_the_yearly_prices():
    """6e2b9d41c7a3, run for real on qmt_test with prod-like rows: the gym
    owner had retyped grupni's lead and the "Za upis" hint every card
    carried, emptied rehabilitacija's note, and typed Dvorana's yearly price
    with its sign (the landing added none to a row's); Individualno's he
    emptied but for its unit; a stale prehrana note lies there since
    18.10.2026. Each plan's card becomes ONE text, its pieces a line each as
    the site showed them (an edit where there is one, else the old
    default, an empty piece dropped), the online plan's in each of the
    three tiers' (Cjenik prints these texts, but for prehrana's), who touched
    a piece last and when its; the pieces' rows go, prehrana's stale note too, uncarried. A plan-backed gym card's
    typed yearly price becomes its plan's slots (an empty amount does not:
    the slot is a number), and both pages read them. Nothing edited:
    nothing written, either way. And back, best effort: each text's first
    line where it differs from the old lead, the yearly slots into the
    cards' columns as the site showed them."""
    mig = _migration("6e2b9d41c7a3_clanarina_texts.py")
    assert (mig.revision, mig.down_revision) == ("6e2b9d41c7a3", "c138157ff6bb")
    assert set(mig.TEXT_KEYS) - set(copy.SLOTS) == {"cjenik.prehrana.text"}   # on no card since 1.12.2026
    for plan in mig.GYM_PLANS:
        assert (copy.SLOTS[f"price.{plan}.year_amount"].default, copy.SLOTS[f"price.{plan}.year_unit"].default) == mig.YEAR_DEFAULT
    assert (copy.GYM_CARD_BLANK["year_price"], copy.GYM_CARD_BLANK["year_unit"]) == mig.YEAR_DEFAULT
    assert not set(mig.OLD_KEYS) & set(copy.SLOTS)                          # the pieces: out of the registry
    uid = make_user("trener@test.local", is_trainer=True); other = make_user("ivan@test.local")
    dvorana, individualno = gym_examples()

    def run(step) -> None:
        with db.engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
            step()

    def years() -> list[tuple[str, str]]:
        return [(g.year_price, g.year_unit) for g in db.gym_cards(all=True)]

    run(mig.upgrade)                                                        # nobody edited a thing:
    run(mig.downgrade)                                                      # nothing written, either way
    assert db.copy_texts() == {} and years() == [mig.YEAR_DEFAULT] * 2

    for key, text, by in [("cjenik.grupni", "Grupe do 8 polaznika, termin rezerviraš u aplikaciji.", uid),
                          ("price.rehabilitacija.note", "", uid), ("price.prehrana.note", "3 € uz dvoranu", uid),
                          ("hero.kicker", "Ostaje kakav jest.", uid),
                          ("cjenik.note", "Upiši se kod trenera.", other)]:          # the latest, by another
        db.set_copy(key, text, by)
    with db.session_scope() as s:
        last = s.get(SiteCopy, "cjenik.note").updated_at
    for card_id, price, unit in ((dvorana, "1.200 €", "/ godišnje"), (individualno, "", "/ god.")):
        db.set_gym_card_field(card_id, "year_price", price, uid)
        db.set_gym_card_field(card_id, "year_unit", unit, uid)
    run(mig.upgrade)
    texts = db.copy_texts()
    end = "\nUpiši se kod trenera.\nMjesečno, otkazivo bilo kad. Ili gotovinom u dvorani."
    assert texts["cjenik.grupni.text"] == "Grupe do 8 polaznika, termin rezerviraš u aplikaciji.\n8, 12 ili 16 treninga" + end
    assert texts["cjenik.rehabilitacija.text"] == mig.OLD_LEADS["rehabilitacija"] + end   # its emptied note dropped
    assert texts["cjenik.prehrana.text"] == mig.OLD_LEADS["prehrana"] + end               # the stale note not carried
    assert texts["cjenik.individualni.text"] == mig.OLD_LEADS["individualni"] + end
    for tier in ("start", "pro", "elite"):
        assert texts[f"cjenik.online.{tier}.text"] == mig.OLD_LEADS["online"] + end, tier
    assert (texts["price.grupni.year_amount"], texts["price.grupni.year_unit"]) == ("1.200 €", "/ godišnje")
    assert texts["price.individualni.year_unit"] == "/ god." and "price.individualni.year_amount" not in texts
    assert set(texts) == {*mig.TEXT_KEYS, "price.grupni.year_amount", "price.grupni.year_unit",
                          "price.individualni.year_unit", "hero.kicker"}   # the pieces gone, the rest kept
    with db.session_scope() as s:                                           # the latest of grupni's pieces
        row = s.get(SiteCopy, "cjenik.grupni.text")
        assert (row.updated_at, row.updated_by) == (last, other)
    assert years() == [("1.200 €", "/ godišnje"), ("", "/ god.")]           # the rows' columns as they were
    landing = TestClient(app).get("/").text                                 # and the pages read them
    one, two = landing.split('id="dvorana"')[1].split('class="card offer')[1:3]
    assert price_line(one, "year") == "1.200 € / godišnje"                  # its own sign, no second one
    assert price_line(two, "year") == "na upit / god."                      # an empty amount: the number's default

    db.set_copy("price.individualni.year_amount", "900", uid)               # typed since, on the new slot
    run(mig.downgrade)                                                      # the way back
    assert db.copy_texts() == {"hero.kicker": "Ostaje kakav jest.",
                               "cjenik.grupni": "Grupe do 8 polaznika, termin rezerviraš u aplikaciji."}
    assert years() == [("1.200 €", "/ godišnje"), ("900", "/ god.")]        # what the site showed


# ---------- the guide through the training (29.10.2026) ----------

VODIC_PARTS = {"h": "naslov", "text": "tekst", "points": "stavka", "after": "tekst ispod popisa"}


def guide_of(page: str) -> tuple[str, str]:
    """The guide on a page (_vodic.html): its title and sections' markup,
    and its button's."""
    sections, rest = page.split('<div class="vodic">')[1].split('<div class="q-nav v-nav">')
    return sections, rest.split("</div>")[0].strip()


def test_the_guide_is_eleven_sections_of_four_slots_its_title_and_its_button():
    """The gym owner's guide (copy.VODIC_SECTIONS), registered by a loop:
    its title, eleven sections of the same four slots (a heading, its
    lines, a list of up to 12, the lines under the list), its button: 46
    slots, every one free text (none required: an emptied one stays
    empty), labelled by its section ("Vodič 5: naslov"). His words, but
    not one emoji (his bullet marks neither: the list's dots replace them),
    each as clean() would store it, and no consent line (the
    questionnaire's last screen asks for it)."""
    keys = [key for key in copy.SLOTS if key.startswith("vodic.")]
    assert keys == ["vodic.title", *(f"vodic.{n}.{part}" for n in range(1, 12) for part in VODIC_PARTS), "vodic.cta"]
    for n in range(1, 12):
        for part, word in VODIC_PARTS.items():
            slot = copy.SLOTS[f"vodic.{n}.{part}"]
            if part == "points":
                assert isinstance(slot, copy.ListSlot) and (slot.max_items, slot.max_chars) == (12, 2000)
            else:
                assert isinstance(slot, copy.Slot) and slot.max == 2000 and not slot.required
            assert slot.label == f"Vodič {n}: {word}"
    assert [(copy.SLOTS[key].default, copy.SLOTS[key].label) for key in ("vodic.title", "vodic.cta")] == [
        ("Dobrodošao/la u vodič kroz trening", "Vodič: naslov"), ("Idemo na upitnik!", "Vodič: gumb")]
    assert [copy.SLOTS[f"vodic.{n}.h"].default for n in (1, 2, 11)] == ["", "Tko sam ja?", "Ispuni anketni upitnik"]
    assert [len(copy.SLOTS[f"vodic.{n}.points"].default) for n in range(1, 12)] == [0, 4, 4, 0, 4, 3, 3, 2, 0, 2, 0]
    assert copy.SLOTS["vodic.5.points"].default[3] == "Hladan znoj, vrtoglavicu, mučninu ili zujanje u ušima"
    assert copy.SLOTS["vodic.7.text"].default == "" and copy.SLOTS["vodic.7.after"].default.endswith("QMove 2x60.")
    texts = [text for key in keys for text in (copy.SLOTS[key].default if key.endswith(".points")
                                                else (copy.SLOTS[key].default,))]
    emoji = re.compile("[\U0001F300-\U0001FAFF☀-➿⬀-⯿️]")
    assert not [t for t in texts if emoji.search(t)] and all(copy.clean(t) == t for t in texts)
    assert not [t for t in texts if "Pristajem" in t]


def test_an_emptied_guide_text_is_nothing_for_a_client_and_a_box_for_the_editor():
    """The guide's texts are slots like any (20.10.2026): POST /copy/{key}
    stores an emptied one as "" and Zadano brings its default back. A
    reader then gets nothing for it, nor what held it: an emptied heading
    no h2, an emptied text or the lines under a list no p, a list emptied
    item by item no ul, a section with all four empty no box; on /vodic
    and on /upitnik alike (one partial). The editor keeps each as an empty
    box (an .ed span; the list's empty <ul> and its "+ Dodaj stavku"),
    which base.html shows in edit mode only."""
    make_user("ivan@test.local", plans=("online",)); make_user("trener@test.local", is_trainer=True)
    upitnik_examples()
    t = client_for("trener@test.local")
    assert t.post("/copy/vodic.2.h", data={"text": "  "}).json() == {"ok": True, "text": "", "default": False}
    for key in ("vodic.3.text", "vodic.5.after", "vodic.9.h", "vodic.9.text"):     # section 9: all four empty now
        assert t.post(f"/copy/{key}", data={"text": ""}).json()["text"] == "", key
    for _ in range(4):                                                              # section 5's list, item by item
        assert t.post("/copy/vodic.5.points", data={"text": "", "index": "0"}).json()["ok"]
    assert db.copy_texts()["vodic.2.h"] == "" and db.copy_texts()["vodic.5.points"] == "[]"
    c = client_for("ivan@test.local")
    for path in ("/vodic", "/upitnik"):
        sections, _ = guide_of(c.get(path).text)
        box = sections.split('<div class="v-sec">')[1:]
        assert len(box) == 10 and "Važna smjernica" not in sections, path                       # section 9: no box
        assert "<h2>" not in box[1] and "Moje ime je Amir Šoša." in box[1], path                 # section 2: no heading
        assert ("<h2><span class=\"t\">Zašto je ova aplikacija drugačija?</span></h2>" in box[2]
                and "<p>" not in box[2] and "<ul>" in box[2]), path                              # section 3: no text
        assert "<ul>" not in box[4] and box[4].count("<p>") == 1 and "Oštru bol" not in box[4], path   # 5: no list, no after
    page = t.get("/vodic").text
    for key, word in (("vodic.2.h", "naslov"), ("vodic.3.text", "tekst"), ("vodic.5.after", "tekst ispod popisa"),
                      ("vodic.9.h", "naslov"), ("vodic.9.text", "tekst"), ("vodic.9.after", "tekst ispod popisa")):
        n = key.split(".")[1]
        assert f'<span class="ed t" data-copy="{key}" data-max="2000" data-label="Vodič {n}: {word}"></span>' in page, key
    for n in (5, 9):                                                               # an empty list and its button
        assert re.search(rf'<ul data-list="vodic.{n}.points" data-max="2000" data-max-items="12" '
                         rf'data-label="Vodič {n}: stavka">\s*</ul>\s*<button type="button" class="act ed-add">'
                         rf'\+ Dodaj stavku</button>', page), n
    assert "body:not(.editing) .vodic :is(h1, h2, p):has(> .ed:empty)" in page       # no room outside edit mode
    assert t.post("/copy/vodic.2.h", data={"reset": "1"}).json() == {"ok": True, "text": "Tko sam ja?", "default": True}
    assert "<h2><span class=\"t\">Tko sam ja?</span></h2>" in client_for("ivan@test.local").get("/vodic").text


def test_vodic_is_the_guide_for_members_and_staff_its_button_to_question_1():
    """/vodic (29.10.2026): the guide on a page of its own, for a member
    with a plan or without one and for the trainer and the owner; a guest
    is sent to log in, to come back to it. A member's page is one task
    (base.html's solo_page: the brand alone in the small pill), staff keep
    their bar and get the editor. Its button is a link to /upitnik?od=1,
    which opens on question 1 (the guide read). No page links to it yet."""
    make_user("ivan@test.local", plans=("online",)); make_user("ana@test.local"); make_user("trener@test.local", is_trainer=True)
    upitnik_examples()
    r = TestClient(app).get("/vodic", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login?next=/vodic"
    for email in ("ivan@test.local", "ana@test.local"):                             # an online plan, and none
        r = client_for(email).get("/vodic", follow_redirects=False)
        assert r.status_code == 200, email
        page = r.text
        assert "<title>Vodič kroz trening — QMT</title>" in page and 'class="topbar compact"' in page, email
        assert 'class="avatar' not in page and 'id="mainNav"' not in page and "data-copy" not in page, email
        sections, button = guide_of(page)
        assert button == '<a class="btn" href="/upitnik?od=1"><span class="t">Idemo na upitnik!</span></a>', email
        assert '<h1 class="q-h" tabindex="-1"><span class="t">Dobrodošao/la u vodič kroz trening</span></h1>' in sections
        assert sections.count('<div class="v-sec">') == 11 and sections.count("<h2>") == 10, email
    assert 'data-start="step-q1"' in client_for("ivan@test.local").get("/upitnik?od=1").text     # where the button leads
    page = client_for("trener@test.local").get("/vodic").text
    assert '<header class="topbar">' in page and 'class="avatar' in page and 'id="copyToggle"' in page
    assert all(f'data-copy="{key}"' in page or f'data-list="{key}"' in page for key in copy.SLOTS if key.startswith("vodic."))
    c = client_for("ivan@test.local")
    for path in ("/", "/raspored", "/karton", "/moja-clanarina", "/prehrana", "/profil", "/treninzi", "/upitnik"):
        assert 'href="/vodic' not in c.get(path).text, path


# ---------- the karton's texts (25.11.2026) ----------

KARTON = [key for key in copy.SLOTS if key.startswith("karton.")]
# the karton's texts that are no control's words (a lead, a hint, a
# kicker, a chip, an empty line, a placeholder): emptied, they stay empty;
# every other karton text is required, its default back when emptied
KARTON_OPTIONAL = {
    "karton.upitnik.eyebrow", "karton.upitnik.old", "karton.upitnik.none_text", "karton.upitnik.none_gym",
    "karton.upitnik.no_plan", "karton.limits.empty", "karton.limits.placeholder",
    # the line with no height (26.11.2026: the height is the karton's, karton.weight.height_*)
    "karton.weight.height_none",
    "karton.weight.empty", "karton.photos.rule", "karton.photos.empty",
    # the documents' chips, the body form's hint, the history's two empty lines (25.11.2026)
    "karton.limits.chip_pdf", "karton.limits.chip_image", "karton.weight.hint", "karton.history.empty",
    "karton.history.unknown",
    # the line in place of the uploads for a member who never had a plan (6.12.2026)
    "karton.limits.no_plan",
    "karton.maxes.empty", "karton.termini.canceled", "karton.termini.empty", "karton.diary.online",
    "karton.diary.outside", "karton.diary.absent_chip", "karton.diary.canceled", "karton.diary.empty",
    # the diary's month calendar (5.12.2026): its legend's words and its empty month's line
    "karton.diary.cal_done", "karton.diary.cal_todo", "karton.diary.cal_absent", "karton.diary.cal_next",
    "karton.diary.cal_none",
    "karton.staff.review", "karton.staff.old",
    "karton.staff.upitnik_none", "karton.staff.limits_flag", "karton.staff.maxes_empty",
    "karton.staff.diary_empty", "karton.staff.own_diary_empty",
    # the gym training's (26.11.2026, build 3): a termin's row with none yet
    # (when it opens, karton.termini.gym_before / _after, went to the tab on 27.11.2026)
    "karton.diary.gym_none_open", "karton.diary.gym_none"}
# texts karton.html printed before they were slots (at b82221d), copied from
# it character for character: what their defaults are (the words before a
# link carry the dash that led to it)
KARTON_BEFORE = {
    "karton.head.title": "Moj karton",
    "karton.upitnik.eyebrow": "Upitnik",
    "karton.upitnik.old": "Stari upitnik —",
    "karton.limits.placeholder": "npr. bol u koljenu pri čučnju, stara ozljeda ramena",
    "karton.weight.more": "prikaži sve",
    "karton.photos.replace": "Zamijeni ovomjesečnu",
    "karton.termini.canceled": "OTKAZANO",
    "karton.termini.open": "Otvori raspored →",
    "karton.diary.canceled": "Otkazano",
    "karton.diary.absent": "Nisam bio/la",
    "karton.osvrt.effort": "Napor (1 lagano – 10 maksimalno)",
    "karton.confirm.osvrt_cta": "Obriši osvrt",
    "karton.confirm.absent_text": "Termin se miče iz dnevnika kao odrađen trening i ostaje zabilježen kao izostanak. "
                                  "Uvijek ga možeš vratiti klikom na Poništi.",
    "karton.staff.answers": "Odgovori",
    "karton.staff.own_diary_empty": "Još nema treninga u dnevniku.",
}


def attended(uid: int, hours_ago: float) -> int:
    """A finished termin uid was booked into (booked directly: book()
    refuses a past one); its id."""
    sid = db.add_oneoff_session("Grupni trening", datetime.now(config.TZ) - timedelta(hours=hours_ago), 60, 8, None)
    with db.session_scope() as s:
        s.add(Booking(user_id=uid, session_id=sid))
    return sid


def legacy_log(uid: int, day: date, effort: int | None, note: str, feeling: str | None = None,
               sets: list[dict] | None = None, session_id: int | None = None) -> int:
    """A TrainingLog row as the plain form of 23.11.2026 left it (an osvrt,
    a training outside a termin with session_id None): none is made since
    26.11.2026 (build 3), the rows already there stay; its id."""
    with db.session_scope() as s:
        row = TrainingLog(user_id=uid, session_id=session_id, date=day, effort=effort, feeling=feeling, note=note,
                          sets=json.dumps(sets or [], ensure_ascii=False))
        s.add(row)
        s.flush()
        return row.id


def gym_rows(uid: int, sid: int, exercise: int) -> int:
    """The member's gym training of a termin (26.11.2026, build 3; since
    27.11.2026 its blocks), made as opening it makes it, a Stanica of an
    exercise with what was asked, a set ticked and the station rated, its
    osvrt: its id."""
    tid = db.gym_training_for(uid, sid, staff=True)
    bid = db.add_gym_block(tid, uid, "stanica", staff=True)
    db.set_gym_station(bid, uid, exercise, 3, 10, None, 20, 60, "", staff=True)
    db.save_gym_done(bid, uid, [{"reps": 10, "kg": 20.0}], staff=True)
    db.rate_gym_block(bid, uid, 8, staff=True)
    db.finish_gym_training(tid, uid, 7, "dobro", "Dvorana.", staff=True)
    return tid


def karton_rows(uid: int, member: bool) -> None:
    """A karton with every kind of row it prints (the long-text walk, the
    edits below): fourteen weights (the history folds; since 25.11.2026 one
    with a document, and a document alone on a day of its own), a photo of
    this month (its file in this test's MEDIA_DIR), a limitation and two
    documents under it (a PDF and an image: both chips), a training outside
    a termin (the plain form's, as it stands on prod) and an online pass
    with their sets (the maxes, the exercise's history). A member's
    (`member`) also: a v2 upitnik that needs a review, in pain; an osvrt
    with sets on a termin (the plain form's), a termin with its gym
    training (26.11.2026), a termin still owed one inside its window, one
    he missed, one the trainer canceled; a booking ahead whose training is
    open, one further ahead and a canceled one."""
    today, n = config.today(), len(db.exercises())
    bench, plank = (db.create_exercise(f"{name} {n}") for name in ("Potisak s klupe", "Plank"))
    entry = {"exercise_id": bench, "name": f"Potisak s klupe {n}", "sets": [{"reps": 6, "kg": 90.0}],
             "at": datetime.now(config.TZ).isoformat(timespec="seconds")}
    for k in range(14):
        db.set_weight(uid, today - timedelta(days=3 * k), Decimal(80) + Decimal(k) / 10)
    db.set_weight(uid, today, None, file=f"sastav-{uid}-{today:%Y%m%d}-0123456789abcdef.pdf",
                  file_name="InBody_analiza_sastava_tijela_studeni.pdf")
    db.set_weight(uid, today - timedelta(days=1), None, file=f"sastav-{uid}-{today:%Y%m%d}-fedcba9876543210.pdf",
                  file_name="Vaga.pdf")
    config.MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    name = f"napredak-{uid}-{today:%Y%m}-0123456789abcdef.jpg"
    Image.new("RGB", (600, 800), (70, 92, 112)).save(config.MEDIA_DIR / name, "JPEG")
    db.set_photo(uid, today.replace(day=1), name)
    db.set_limitations(uid, "Bol u koljenu pri čučnju.")
    db.add_limitation_file(uid, f"nalaz-{uid}-0123456789abcdef.pdf", "Nalaz_magnetske_rezonance_desnog_koljena_ortopedija")
    db.add_limitation_file(uid, f"nalaz-{uid}-fedcba9876543210.jpg", "Sken")
    legacy_log(uid, today - timedelta(days=2), 7, "Sam u teretani.", feeling="dobro", sets=[entry])
    pid = db.create_program(f"Online {n}", None, "pocetna", "cijelo")
    did = db.add_day(pid)
    item = db.add_day_item(did, plank, "trening")
    db.update_day_item(item, "trening", 3, None, 40, None, None, "")
    done = db.start_pass(uid, db.get_program(pid), db.get_day(did))
    db.save_sets(done.id, uid, db.get_day_item(item), [{"seconds": 40}], db.exercise(plank))
    db.finish_pass(done.id, uid, 6, None, "")
    if not member:
        return
    answers = {"q1": "Gubitak težine", "q2": "3", "q3": "45-60", "q4": "U teretani", "q14": 5, "q16": "donji dio leđa",
               "q15": True, "q17": "Operacija koljena."}
    db.save_onboarding(uid, json.dumps(answers), 6.4, "srednja", "cijelo", version=2, pain_level=5, pain_high=False,
                       needs_review=True, consented_at=datetime.now(config.TZ))
    gone = attended(uid, 50)
    legacy_log(uid, (datetime.now(config.TZ) - timedelta(hours=50)).date(), 8, "Dobar dan.", feeling="odlicno",
               sets=[entry], session_id=gone)
    gym_rows(uid, attended(uid, 26), bench)                                    # a gym training (26.11.2026)
    attended(uid, 3)                                                           # owed its training, inside its window
    db.mark_session_absent(uid, attended(uid, 75))
    db.set_session_canceled(attended(uid, 100), True)
    soon = db.add_oneoff_session("Grupni trening", datetime.now(config.TZ) + timedelta(hours=2), 60, 8, None)
    with db.session_scope() as s:                                              # its training open: "Upiši trening →"
        s.add(Booking(user_id=uid, session_id=soon))
    for days, canceled in ((1, False), (2, True)):
        sid = db.add_oneoff_session("Grupni trening", datetime.now(config.TZ) + timedelta(days=days), 60, 8, None)
        with db.session_scope() as s:
            s.add(Booking(user_id=uid, session_id=sid))
        db.set_session_canceled(sid, canceled)


def spans(page: str, key: str) -> list[str]:
    """The texts the page prints for slot `key`, a reader's span.t or the
    editor's span.ed.t (its key on it)."""
    return [unescape(t) for t in re.findall(rf'<span class="ed t" data-copy="{re.escape(key)}"[^>]*>(.*?)</span>', page, re.S)]


def test_every_karton_text_is_a_slot_with_the_words_the_page_printed():
    """Every static text of the karton is a slot (25.11.2026): 114 of them
    (110, and the same day's later build's 16: the documents, the body
    form's hint, "Povijest vježbe", the document's confirm; since
    26.11.2026 the height's six, karton.weight.height_*, in place of the
    three that led to /profil: 129; then build 3, the gym training, took
    the plain form's seventeen away, its exercise block's nine, the osvrt
    form's five, "Ispuni osvrt", its Spremi and "bez osvrta", and brought
    eight: a termin's row's state and its way in, the termini's, a training
    outside a termin's "Dodaj trening": 120; on 27.11.2026 build 2 of the
    dvoranski treninzi took six to the tab, "+ Dodaj trening izvan
    termina", its form's heading, "Dodaj trening" and "Odustani", and the
    termini's hint when a training opens, its two halves),
    karton.<area>.<name>, registered area by area in the page's order
    (copy.KARTON_AREAS: the panel lists them so, each once), every one a
    text of CAP characters labelled for the editor's bar ("Karton: naslov",
    "Karton · masa: gumb Upiši", "Karton · osvrt: polje Napor"). A control's
    words are required, a lead, a hint, a kicker, a chip, an empty line or
    a placeholder not. Their defaults are what karton.html printed before,
    character for character (spot-checked against its old texts), each as
    clean() keeps a text; the weight card's heading is "Tjelesna
    kompozicija" since the later build (Amir: "Tjelesna masa tu bi
    promijenio u tjelesna kompozicija"). 115 since 1.12.2026: what the
    questionnaire is for with a gym plan alone (karton.upitnik.none_gym);
    its kicker is "Upitnik" since then ("Online trening — upitnik" before:
    the gym's members fill it too). 121 since 5.12.2026: the diary's month
    calendar (karton.diary.cal_*: its legend's four words, "Cijeli mjesec",
    its empty month's line). 117 since 6.12.2026: the height a field of
    the body form (its toggle's and its form's four words went, the two
    numbers' labels came: karton.weight.height_label, .mass_label), the
    maxes' formula line and a staff member's own lead went. 112 the same
    day: the head's lead, the empty photos card's hint and the diary's three
    leads went (the owner: "Lets remove useless text like "Dnevnik treninga,
    upitnik i termini na jednom mjestu." in the Karton"). 113 the same day:
    the line in place of the uploads for a member who never had a plan
    (karton.limits.no_plan, the owner: "1) yes")."""
    assert len(KARTON) == 113 and KARTON == [k for k in copy.SLOTS if k.startswith("karton.")]
    for gone in ("karton.outside.add", "karton.outside.title", "karton.outside.create", "karton.outside.cancel",
                 "karton.termini.gym_before", "karton.termini.gym_after",          # the tab's since 27.11.2026
                 "karton.head.lead", "karton.photos.hint", "karton.diary.lead",     # 6.12.2026: filler
                 "karton.staff.diary_lead", "karton.staff.own_diary_lead"):
        assert gone not in copy.SLOTS, gone
    areas = [key.split(".")[1] for key in KARTON]
    assert list(dict.fromkeys(areas)) == list(copy.KARTON_AREAS)                 # area by area, in the page's order
    assert [key for _, keys in copy.KARTON_PANEL for key in keys] == KARTON      # the panel: every one, once, in order
    assert [caption for caption, _ in copy.KARTON_PANEL] == list(copy.KARTON_AREAS.values())
    for key in KARTON:
        slot = copy.SLOTS[key]
        assert isinstance(slot, copy.Slot) and slot.max == copy.CAP, key
        assert slot.label.startswith("Karton") and slot.label.count(":") == 1, key
        assert slot.default and copy.clean(slot.default) == slot.default, key
        assert slot.required == (key not in KARTON_OPTIONAL), key
    assert len(KARTON_OPTIONAL) == 39 and KARTON_OPTIONAL <= set(KARTON)   # 45 since 5.12.2026: the calendar's five;
    # 43 since 6.12.2026: the maxes' formula line and a staff member's own lead went; 38 the same day: the
    # head's lead, the photos' hint and the diary's three leads; 39 then: the line with no plan
    for key, label in (("karton.head.title", "Karton: naslov"), ("karton.weight.add", "Karton · masa: gumb Upiši"),
                       ("karton.osvrt.effort", "Karton · osvrt: polje Napor")):
        assert copy.SLOTS[key].label == label, key
    assert {key: copy.SLOTS[key].default for key in KARTON_BEFORE} == KARTON_BEFORE
    assert copy.SLOTS["karton.weight.title"].default == "Tjelesna kompozicija"
    assert copy.KARTON_AREAS["weight"] == "Tjelesna kompozicija" and copy.KARTON_AREAS["history"] == "Povijest vježbe"
    assert len({copy.SLOTS[key].label for key in KARTON}) == len(KARTON)        # the bar names each one apart


def test_a_required_karton_text_comes_back_and_an_optional_one_stays_empty():
    """POST /copy/{key} on every karton text, emptied: a required one (a
    control's words) is its default again, no row stored; an optional one is
    stored empty. Zadano brings each back."""
    make_user("trener@test.local", is_trainer=True)
    t = client_for("trener@test.local")
    for key in KARTON:
        slot = copy.SLOTS[key]
        r = t.post(f"/copy/{key}", data={"text": " \n "}).json()
        if slot.required:
            assert r == {"ok": True, "text": slot.default, "default": True} and key not in db.copy_texts(), key
        else:
            assert r == {"ok": True, "text": "", "default": False} and db.copy_texts()[key] == "", key
            assert t.post(f"/copy/{key}", data={"reset": "1"}).json()["text"] == slot.default, key
    assert db.copy_texts() == {}


def test_an_edited_karton_text_shows_where_each_view_prints_it():
    """An edited karton text prints in its place on every view that prints
    it: the title on a member's own and a staff member's own (not on the
    trainer's view of a client, "Karton — <ime>"), a card's heading and the
    rows' words on all three, the staff variants on theirs alone; a member
    reads a bare span.t, the editor his span.ed.t. A confirm dialog's texts
    and a placeholder are attributes: an edit shows in them."""
    ivan = make_user("ivan@test.local", plans=("grupni",)); trener = make_user("trener@test.local", is_trainer=True)
    upitnik_examples()
    karton_rows(ivan, member=True); karton_rows(trener, member=False)
    new = {"karton.head.title": "Moja knjižica", "karton.limits.title": "Što me boli",
           "karton.weight.add": "Novi unos", "karton.diary.sets": "Sve serije", "karton.diary.gym_fill": "Upiši svoj trening",
           "karton.staff.answers": "Svi odgovori", "karton.weight.mass_label": "Kilaža",
           "karton.diary.gym_none_open": "trening čeka upis", "karton.termini.gym_link": "Na trening →",
           "karton.confirm.absent_title": "Nisi došao/la?", "karton.confirm.weight_cta": "Makni unos",
           "karton.limits.placeholder": "npr. leđa"}
    t = client_for("trener@test.local")
    for key, text in new.items():
        assert t.post(f"/copy/{key}", data={"text": text}).json()["text"] == text, key
    mine, own, view = (client_for("ivan@test.local").get("/karton").text, t.get("/karton").text,
                       t.get(f"/karton/{ivan}").text)
    # the termini's way into a gym training is the raspored's card's alone
    # since 27.11.2026 (build 2 of the dvoranski treninzi: the tab lists them)
    raspored = client_for("ivan@test.local").get("/raspored").text
    for key, pages in (("karton.head.title", (mine, own)), ("karton.limits.title", (mine, own, view)),
                       ("karton.weight.add", (mine, own)), ("karton.diary.sets", (mine, own, view)),
                       ("karton.diary.gym_fill", (mine,)), ("karton.staff.answers", (view,)),
                       ("karton.weight.mass_label", (mine, own, view)), ("karton.diary.gym_none_open", (mine, view)),
                       ("karton.termini.gym_link", (raspored,))):
        for page in pages:
            shown = spans(page, key) if 'id="copyToggle"' in page else [
                unescape(x) for x in re.findall(r'<span class="t">(.*?)</span>', page, re.S)]
            assert new[key] in shown, (key, page is mine, page is own)
    assert '<h1><span class="t">Moja knjižica</span></h1>' in mine and "Moja knjižica" not in view.split("</h1>")[0]
    page = own.split('<section class="card k-texts"')[0]                                    # the page, not the panel
    assert "Svi odgovori" not in mine and "Svi odgovori" not in page
    assert "Tvoj vlastiti karton" not in own and "karton.staff.own_lead" not in own          # gone (6.12.2026)
    assert "Upiši svoj trening" not in view and "Na trening →" not in view and "Na trening →" not in page   # his own way in
    assert "Na trening →" not in mine                                                       # the raspored's alone
    assert 'data-confirm-title="Nisi došao/la?"' in mine and 'data-confirm-cta="Makni unos"' in mine
    assert 'data-confirm-cta="Makni unos"' in own and 'data-confirm-cta="Makni unos"' not in view   # his rows only
    assert 'placeholder="npr. leđa">' in mine
    assert "Obrisati unos?" in mine and 'data-copy="' not in mine                           # the others as they were


def test_an_emptied_karton_text_prints_nothing_for_a_member():
    """An emptied optional karton text is nothing for a member, nor what
    holds it (the head has no lead since 6.12.2026: with no body rows no
    <p> under the title), an empty line no <p>, a kicker no <div>, a chip no <span>, a hint no <p>,
    an emptied placeholder no attribute, and a block of the upitnik whose
    texts are all empty no block. The editor keeps each as an empty box,
    which the page's CSS takes away outside edit mode."""
    ivan = make_user("ivan@test.local", plans=("grupni",)); make_user("ana@test.local"); make_user("trener@test.local", is_trainer=True)
    upitnik_examples()
    karton_rows(ivan, member=True)
    t = client_for("trener@test.local")
    emptied = ("karton.diary.online", "karton.diary.absent_chip", "karton.diary.canceled",
               "karton.weight.height_none", "karton.termini.canceled", "karton.diary.gym_none_open", "karton.upitnik.eyebrow",
               "karton.upitnik.no_plan", "karton.weight.empty", "karton.photos.empty",
               "karton.limits.empty", "karton.staff.review", "karton.limits.chip_pdf", "karton.limits.chip_image",
               "karton.weight.hint", "karton.history.empty")
    for key in emptied:
        assert t.post(f"/copy/{key}", data={"text": ""}).json()["text"] == "", key
    mine = client_for("ivan@test.local").get("/karton").text
    for gone in ('<span class="chip">', '<span class="chip off">', 'class="hint mx-hint"', "<strong style=",
                 'class="hint le-state"', '<span class="eyebrow">', 'class="hint ms-hint"'):
        assert gone not in mine, gone
    online = mine.split('<div class="log-entry online"')[1].split('<div class="log-entry')[0]
    assert "le-kicker" not in online and '<div class="le-head">' in online       # the online pass: no kicker
    assert mine.count('<div class="le-kicker"><span class="t">') == 1            # the other kicker stays
    assert '<div class="le-kicker"><span class="t">Trening</span></div>' in mine
    assert '<div class="le-kicker">Grupni trening</div>' in mine                  # a gym training's: its title, no slot
    assert '<p class="hint">\n  <span class="k-body">' in mine                    # no lead (6.12.2026): the body rows alone
    ana = client_for("ana@test.local").get("/karton").text                       # her own: no plan, nothing written
    assert re.search(r"</h1>\s*(<!--.*?-->\s*)?<div class=\"k-cards\">", ana)    # no lead, no body line: no <p>
    assert '<section class="upitnik' not in ana and 'class="kc-empty"' not in ana
    seen = t.get(f"/karton/{ivan}").text
    for key in ("karton.diary.absent_chip", "karton.diary.canceled", "karton.staff.review", "karton.upitnik.eyebrow"):
        assert f'<span class="ed t" data-copy="{key}"' in seen and spans(seen, key) == [""] * len(spans(seen, key)), key
    assert "body:not(.editing) :is(.upitnik .eyebrow" in seen and ":has(> .ed:empty)" in seen


def test_the_editors_own_karton_holds_every_karton_text():
    """A staff member's own karton carries every karton text (25.11.2026):
    the panel "Svi tekstovi kartona" under the diary lists each, its label
    over its span, area by area under the areas' captions, so the texts only
    a member, the trainer's view or a confirm dialog prints are in his
    reach: every karton key has its span on the page. It shows in edit mode
    only (its CSS). A member's karton and the trainer's view of a client
    have no panel."""
    ivan = make_user("ivan@test.local", plans=("grupni",)); make_user("trener@test.local", is_trainer=True)
    t = client_for("trener@test.local")
    own = t.get("/karton").text
    assert all(f'data-copy="{key}"' in own for key in KARTON)
    panel = own.split('<section class="card k-texts" aria-labelledby="k-texts-h">')[1].split("</section>")[0]
    assert '<h2 id="k-texts-h">Svi tekstovi kartona</h2>' in panel
    assert re.findall(r"<h3>([^<]*)</h3>", panel) == list(copy.KARTON_AREAS.values())
    rows = re.findall(r'<div><dt>([^<]*)</dt><dd><span class="ed t" data-copy="([^"]+)"', panel)
    assert [key for _, key in rows] == KARTON and all(unescape(label) == copy.SLOTS[key].label for label, key in rows)
    assert ".k-texts { display:none; }" in own and "body.editing .k-texts { display:block;" in own
    for page in (client_for("ivan@test.local").get("/karton").text, t.get(f"/karton/{ivan}").text):
        assert 'class="card k-texts"' not in page


# ---------- every member-facing text (25.11.2026) ----------
#
# The owner to Amir: "svugdje ikad uvest pravilo da može uređivat"; to
# Fable: "If there is a place where he is not allowed to change text, lets
# allow it". Every static text of every page a member or a guest reaches is
# a slot (the pages that had none, and what was still a literal on the
# landing, /moja-clanarina and /prehrana), and /tekstovi lists every plain
# slot. The static rule (no literal text on such a page) and /tekstovi's
# grouping are tests/test_copy_rule.py's.

NEW_PREFIXES = ("raspored.", "treninzi.", "program.", "dan.", "player.", "kraj.", "leave.", "profil.", "auth.", "app.",
                "period.", "landing.", "clanarina.h.title", "clanarina.plan.", "clanarina.chip.", "clanarina.fact.",
                "clanarina.status.", "clanarina.portal", "clanarina.switch.", "clanarina.to_card.", "clanarina.subscribe",
                "clanarina.lapsed.", "clanarina.addon.", "clanarina.bills.portal",
                "clanarina.bills.col_", "prehrana.kicker", "prehrana.text_", "prehrana.hint_", "prehrana.open")
NEW = [key for key in copy.SLOTS if key.startswith(NEW_PREFIXES)]
# the gym training's page (26.11.2026, build 3; since 27.11.2026 its blocks, Stanica and Kružni set):
# gym.<area>.* (the landing's gym.kicker and gym.h2 are the landing's), and
# since 27.11.2026 its tab's, "Dvoranski treninzi" (gym.tab.*, build 2)
GYM_PREFIXES = ("gym.head.", "gym.state.", "gym.chooser.", "gym.add.", "gym.next", "gym.block.", "gym.whatnext",
                "gym.form.", "gym.station.", "gym.card.", "gym.circuit.", "gym.overview.", "gym.done.", "gym.foot.",
                "gym.osvrt.", "gym.confirm.", "gym.tab.")
# of them, the ones that are no control's words (a kicker, a state's whole
# sentence, a lead line, an empty block's word; the tab's lead, its gate's
# sentence, the words around the hours, its empty line; its second, under
# "Zadnji treninzi", went with the section on the evening of 27.11.2026):
# emptied, they stay empty (tests/test_gym.py's too, the training page's)
GYM_OPTIONAL = {"gym.head.kicker", "gym.state.closed", "gym.state.staff", "gym.osvrt.kicker", "gym.chooser.own",
                "gym.block.circuit", "gym.whatnext", "gym.overview.empty_station", "gym.overview.empty_circuit",
                "gym.tab.lead", "gym.tab.no_plan", "gym.tab.next_opens", "gym.tab.next_hours", "gym.tab.none"}
# paying (30.11.2026): the payment window, an online tier's confirmation,
# the two legal texts, the held plans' buttons. Of them, the ones that are no
# control's words (a kicker, a lead, a hint, what follows an uplata, a unit)
PAY_PREFIXES = ("uplata.", "pretplata.", "pravno.", "clanarina.pay.")
PAY_OPTIONAL = {"uplata.kicker", "uplata.code.text", "uplata.code.phone", "uplata.after_slots", "uplata.after_month",
                "uplata.per", "pretplata.lead", "pretplata.renews_month", "pretplata.renews_year"}
# the ones that are no control's words (a lead, a hint, a kicker, a chip, a
# state's word, an empty line, a placeholder): emptied, they stay empty
NEW_OPTIONAL = {
    "clanarina.chip.spent", "raspored.termin.spent", "auth.modal.lead", "profil.push.lead",
    "landing.offer.featured", "landing.gallery.kicker",
    "clanarina.plan.kicker", "clanarina.chip.active", "clanarina.chip.due", "clanarina.chip.lapsed",
    "clanarina.chip.cancelling", *(k for k in copy.SLOTS if k.startswith("clanarina.status.")),
    "clanarina.switch.kicker", "clanarina.to_card.hint", "clanarina.lapsed.hint", "raspored.upitnik.text",
    "clanarina.addon.gym", "clanarina.addon.online",
    "prehrana.kicker", "prehrana.text_a", "prehrana.text_app", "prehrana.text_b", "prehrana.hint_a",
    "prehrana.hint_bold", "prehrana.hint_b",
    "raspored.series.booked", "raspored.report.nothing", "raspored.next.kicker", "raspored.next.canceled",
    "raspored.next.cutoff", "raspored.month.legend_covered", "raspored.month.legend_grace", "raspored.month.legend_mine",
    "raspored.month.legend_today", "raspored.month.legend_busy", "raspored.plan.until", "raspored.month.none", "raspored.week.beyond",
    # a plan's two dates and the month's line with no day open (15.12.2026);
    # /moja-clanarina's "najkasnije do" before dospijeće (clanarina.status.was
    # is among the status's, above)
    "raspored.plan.was", "raspored.plan.pay", "raspored.month.pick", "clanarina.fact.latest",
    "raspored.week.empty", *(k for k in copy.SLOTS if k.startswith("raspored.state.")), "raspored.termin.need",
    "raspored.day.none", "raspored.gate.none", "raspored.gate.renew", "raspored.sheet.late", "raspored.sheet.booked",
    "raspored.sheet.free",
    "treninzi.head.lead", "treninzi.no_plan.title", "treninzi.no_plan.text", "treninzi.upitnik.text",
    "treninzi.empty.title", "treninzi.empty.text",
    "program.head.venue", "program.state.open", "program.state.stale", "program.empty", "program.empty_staff",
    "dan.meta.circuit", "dan.state.new", "dan.state.open", "dan.video.hint", "dan.exercise.no_video", "dan.empty",
    "dan.empty_staff",
    "player.round.kicker", "player.saved", "player.round.intro", "player.optional", "player.step.kicker",
    "player.step.extra_set", "player.list.circuit", "player.list.swapped",
    "kraj.kicker_done", "kraj.kicker_stale", "kraj.stale_tail", "kraj.effort_low", "kraj.effort_high",
    "kraj.note_placeholder", "leave.lead_player", "leave.lead_kraj",
    "profil.head.lead", "profil.welcome", "profil.form.phone_placeholder", "profil.account.since",
    "auth.login.lead", "auth.login.no_account", "auth.login.invite_only", "auth.closed", "auth.signup.lead_open",
    "auth.signup.invite", "auth.signup.name_placeholder", "auth.signup.have_account", "auth.forgot.lead",
    "auth.reset.lead", "auth.verify.sent_to", "auth.verify.click", "auth.verify.hours", "auth.verify.reset_valid",
    "auth.verify.reset_hours",
    # the verification link's page (6.12.2026): its lead and the words before its link
    "auth.confirm.lead", "auth.confirm.reset",
    "app.install.lead", "app.install.ios_press", "app.install.ios_share", "app.install.ios_where",
    "app.install.android_menu", "app.install.pick", "app.install.pick_item", "app.feedback.one", "app.feedback.note",
    "app.phone.lead", "app.push.lead",
    # a member's calendar (7.12.2026): what it shows of a termin besides its
    # title and time (since 8.12.2026 his Google Calendar; the link's card's
    # lead and hint went with the link)
    "profil.kalendar.location", "profil.kalendar.description",
    # logging in with Google (7.12.2026): the word over its button, the
    # completion page's line before the address, the profile's line for an
    # account with no password
    "auth.google.or", "auth.google.as", "profil.account.google",
    # his Google calendar (8.12.2026): the card's lead, the words before the
    # Google account's address, the broken connection's sentence (the
    # link's own lead and hint under it went the same day); the raspored's
    # card: its caption, its sentence, its broken connection's sentence
    "profil.kalendar.g_lead", "profil.kalendar.g_on", "profil.kalendar.g_broken",
    "raspored.gkal.kicker", "raspored.gkal.lead", "raspored.gkal.broken"}
# texts the pages printed before they were slots (at 72238fa), copied from
# them character for character: their defaults
NEW_BEFORE = {
    "raspored.series.until": "Isti termin svaki tjedan do",
    "raspored.report.why_prozor": "termin je predaleko unaprijed",
    "raspored.gate.none": "Nemaš aktivnu članarinu — bez nje rezervacija nije moguća.",
    "raspored.gate.renew": "— za kasnije termine produlji članarinu.",
    "raspored.state.mine": "rezervirano ✓",
    "treninzi.upitnik.text": "Prema odgovorima te svrstavamo u razinu (početna / srednja / napredna) — programi se "
                             "otvaraju odmah.",
    "dan.state.open": "U tijeku — nastavi gdje si stao/la.",
    "dan.drop.text": "Spremljene serije ovog pokušaja se brišu. Trening možeš započeti ponovno.",
    "dan.exercise.rest_after": "Odmor nakon vježbe:",
    "player.swap.toggle": "⇄ Zamijeni vježbu",
    "player.round.done_last": "odrađen — završi",
    "leave.lead_kraj": "Osvrt još nije spremljen. Spremi ga i trening je završen, ili trening odbaci — odbačenom se "
                       "brišu spremljene serije.",
    "kraj.note_placeholder": "npr. kilaže, što je išlo dobro/loše",
    "profil.welcome": "Dobrodošao/la! Dopuni osnovne podatke da te trener zna voditi — treba nam minuta.",
    "auth.signup.invite": "Račun zasad mogu otvoriti samo pozvani članovi — javi se treneru za pozivnicu.",
    "auth.back_to_login": "← natrag na prijavu",
    "app.install.pick_item": "„Dodaj na početni zaslon”",
    "app.confirm.title": "Jesi li siguran/na?",
    "app.door.online": "Otvori online treninge",
    # (clanarina.status.grace, "— članarina vrijedi još do", left on
    # 15.12.2026: "Još možeš rezervirati i trenirati do", the member's words
    # for the three dates)
    "clanarina.status.valid": "Članarina vrijedi do",
    "prehrana.text_b": "— aplikaciju u koju opišeš što si jeo svojim riječima, a ona izračuna kalorije i "
                       "makronutrijente te ih usporedi s tvojim ciljevima.",
    "landing.cta.choose": "Odaberi plan →",
}
# each page's word at the start of its texts' labels (the editor's bar)
NEW_LABELS = {"raspored": "Raspored", "treninzi": "Online treninzi", "program": "Online treninzi",
              "dan": "Online treninzi", "player": "Trening", "kraj": "Trening · kraj", "leave": "Trening · izlazak",
              "profil": "Profil", "app": "Aplikacija", "period": "Mjesečno / Godišnje", "landing": "Početna",
              "clanarina": "Članarina", "prehrana": "Prehrana",
              "auth": ("Prijava", "Registracija", "Zaboravljena lozinka", "Nova lozinka", "Provjeri email",
                       "Potvrdi email", "Prozor prijave")}


def test_every_new_text_is_a_slot_with_the_words_the_page_printed():
    """Every static text of the pages that had none, and what was still a
    literal on the landing, /moja-clanarina and /prehrana, is a slot
    (25.11.2026): 268 of them, <page>.<area>.<name> (the old pages keep
    their prefixes, clanarina.*, prehrana.*, the landing's new ones
    landing.*), each a text of CAP characters, its label beginning with its
    page's word in the editor's bar ("Raspored · termin: gumb Rezerviraj
    (i u prozoru termina)", "Trening · krug: gumb, iza broja kruga",
    "Prijava: naslov (i kartica u prozoru)"). A control's words are
    required, the karton's rule; a lead, a hint, a kicker, a chip, a
    state's word, an empty line or a placeholder not. Their defaults are
    what the pages printed, character for character (spot-checked against
    their old texts), each as clean() keeps a text. 270 since 26.11.2026:
    the profile's "Visina (cm)" left (the karton's since), the phone
    reminder's three came (app.phone.*, its lead optional); 271 the same
    day, a dvoranski day's empty slot on the day's page (dan.slot,
    "Prazno mjesto", required); 274 since 27.11.2026, the profile's
    "Spol" (profil.form.sex, its label, and .sex_none, its none option,
    required; .sex_hint, its hint, optional); 270 since 30.11.2026: that
    hint left, with the raspored's views' and months' words (icons and
    arrows since: raspored.view.*, raspored.month.prev / .next), and
    "Produljeno za" came (clanarina.fact.extended, required). Three of
    their defaults changed that day, when how an uplata is paid left every
    text. 271 the same evening: the month's legend for the grace week
    (raspored.month.legend_grace, optional); 278 with the plans held by
    termini (clanarina.chip.spent, .status.slots and .status.spent
    optional, .fact.slots, raspored.slots.left / .more and
    raspored.report.spent required; raspored.termin.spent optional); 282
    with the login window's line (auth.modal.lead, optional), what it goes
    on to and whom to ask (.for and .ask, required); 294 with the
    profile's "Obavijesti" (profil.push.*, its lead optional); 297 with
    until when bought termini last (clanarina.fact.slots_until, required)
    and that they have ended (clanarina.status.slots_ended and .slots_ask,
    optional); 294 with the desktop's three week buttons gone
    (raspored.week.prev / .today / .next, required); 297 since 1.12.2026,
    the card that asks for the questionnaire (raspored.upitnik.*, its text
    optional) less Cjenik's "Najpopularnije"; 298 since 3.12.2026, "Odaberi…"
    in "Spol" until one is chosen (profil.form.sex_choose, required);
    303 since 5.12.2026, the notifications reminder (app.push.*, its lead
    optional); 304 the same evening, the month's legend for its bars
    (raspored.month.legend_busy, optional); 308 since 6.12.2026, the
    sign-up's line on the legal pages (auth.signup.legal_*, four, required);
    313 the same day, the verification link's page, which asks for the
    password (auth.confirm.*: its lead and the words before its link
    optional); 333 since 7.12.2026, a member's termini in his own calendar:
    the profile's card "Kalendar" and what his calendar shows of a termin
    (profil.kalendar.*, nineteen: the card's lead and hint, the address and
    the line about the app optional) and the next termin's way to the card
    (raspored.next.calendar, required); 338 the same day, logging in with
    Google (auth.google.*: its button and its failure's sentence required,
    the word over the button and the completion page's line optional) and
    the profile's line for an account with no password
    (profil.account.google, optional); 351 since 8.12.2026, his Google
    calendar's block on the card "Kalendar", the caption over the link
    under it and the link's own lead and hint there (profil.kalendar.g_*,
    .other, .other_lead, .other_hint, thirteen: the block's lead, the words
    before the Google account's address, the broken connection's sentence
    and the link's lead and hint optional); 334 the same day, the link gone
    (the owner: "I prefer google only, remove it completely"): its card's
    texts (profil.kalendar.*, eighteen), the Google block's own title (the
    card is the block alone) and the next termin's way to the card
    (raspored.next.calendar) went, the raspored's Google calendar card came
    (raspored.gkal.*, three, optional: its caption, its sentence, the
    broken connection's; its buttons are the profile's). 339 since
    15.12.2026, the member's words for a plan's three dates: under the
    month and the week its past "je vrijedila do" and "Uplata najkasnije
    do" (raspored.plan.was, .pay), the month's line with no day open
    (raspored.month.pick), /moja-clanarina's "najkasnije do" in "Sljedeća
    uplata" (clanarina.fact.latest) and its paid period over before a later
    payment day (clanarina.status.was), all five optional; the grace
    week's words changed with them (clanarina.status.grace)."""
    assert len(NEW) == 339
    for key in NEW:
        slot = copy.SLOTS[key]
        assert isinstance(slot, copy.Slot) and slot.max == copy.CAP, key
        assert slot.default and copy.clean(slot.default) == slot.default, key
        assert slot.required == (key not in NEW_OPTIONAL), key
        assert slot.label.startswith(NEW_LABELS[key.split(".")[0]]), key
    assert NEW_OPTIONAL <= set(NEW) and len(NEW_OPTIONAL) == 149
    assert {key: copy.SLOTS[key].default for key in NEW_BEFORE} == NEW_BEFORE
    for key, label in (("raspored.termin.book", "Raspored · termin: gumb Rezerviraj (i u prozoru termina)"),
                       ("player.round.done", "Trening · krug: gumb, iza broja kruga"),
                       ("auth.login.title", "Prijava: naslov (i kartica u prozoru)")):
        assert copy.SLOTS[key].label == label, key


def test_a_required_new_text_comes_back_and_an_optional_one_stays_empty():
    """POST /copy/{key} on every new text, emptied: a required one (a
    control's words) is its default again, no row stored; an optional one
    is stored empty. Zadano brings each back."""
    make_user("trener@test.local", is_trainer=True)
    t = client_for("trener@test.local")
    for key in NEW:
        slot = copy.SLOTS[key]
        r = t.post(f"/copy/{key}", data={"text": " \n "}).json()
        if slot.required:
            assert r == {"ok": True, "text": slot.default, "default": True} and key not in db.copy_texts(), key
        else:
            assert r == {"ok": True, "text": "", "default": False} and db.copy_texts()[key] == "", key
            assert t.post(f"/copy/{key}", data={"reset": "1"}).json()["text"] == slot.default, key
    assert db.copy_texts() == {}


def online_member(email: str, plans: tuple[str, ...] = ("grupni", "online"), level: str = "srednja") -> int:
    """A member with `plans` and, with online among them, an upitnik of
    razina `level` (an old one, version 1: tests/test_player.py's)."""
    from qmt import upitnik
    uid = make_user(email, plans=plans)
    if "online" in plans:
        db.save_onboarding(uid, json.dumps({q["key"]: 0 for q in upitnik.QUESTIONS_V1}), 0, level, "cijelo", version=1,
                           pain_level=None, pain_high=False, needs_review=False, consented_at=None)
    return uid


def online_day(level: str = "srednja", venue: str = "online") -> dict:
    """A programme of `level` and its Trening 1, every kind of row the day
    page and the player print: a weekday and an intro video, in Glavni dio
    A a weighted exercise (rests, a rep's note, its cues, a swap) and a
    timed one with no video, in Glavni dio B a circuit of two rounds (its
    rest after a round) of two exercises. Its steps: 1 and 2 the
    exercises, 3 and 4 the rounds. {pid, did, base, items}."""
    n = len(db.exercises())
    ex = {name: db.create_exercise(f"{name} {n}") for name in ("Goblet čučanj", "Iskorak", "Plank", "Sklekovi", "Most")}
    db.update_exercise(ex["Goblet čučanj"], f"Goblet čučanj {n}", "Pete na podu.", "Do paralele i natrag.", "noge",
                       {ex["Iskorak"]})
    pid = db.create_program(f"Program {n}", "Uvod.", level, "cijelo", venue)
    did = db.add_day(pid)
    db.update_day(did, "Cijelo tijelo", 0, "Uvod dana.")
    db.set_day_video(did, f"dan-{did}-0123456789abcdef.mp4")
    items = {}
    for name, section, sets, reps, seconds, rest, after in (
            ("Goblet čučanj", "trening", 3, 10, None, 60, 90), ("Plank", "trening", 3, None, 40, None, None),
            ("Sklekovi", "trening_b", None, 10, None, None, None), ("Most", "trening_b", None, 12, None, None, None)):
        items[name] = db.add_day_item(did, ex[name], section)
        db.update_day_item(items[name], section, sets, reps, seconds, rest, after, "")
    db.set_circuit(did, "trening_b", 2, 120)
    return {"pid": pid, "did": did, "base": f"/treninzi/{pid}/dan/{did}", "items": items, "ex": ex}


def reader(page: str) -> str:
    """A page's main as a reader reads it: tags dropped where they stand,
    entities read, whitespace collapsed (read(), on <main> alone)."""
    return read(page.split("<main", 1)[1].split("</main>", 1)[0])


def test_an_edited_member_text_shows_where_it_is_printed():
    """An edited text prints in its place for every viewer who gets it: a
    guest's login page and the login window on the landing (one slot for
    both, auth.*), a client's raspored and player, the trainer's raspored
    (his variant, Polaznici, and the heading both share) and his day page
    (Uredi trening); a reader a bare span.t, the editor his span.ed.t. A
    confirm's title, a placeholder and a script's words are printed with
    copy_text: an edit shows in them at the next load."""
    trener = make_user("trener@test.local", is_trainer=True)
    ivan = online_member("ivan@test.local")
    d = online_day()
    start = datetime.now(config.TZ) + timedelta(days=2)
    sid = db.add_oneoff_session("Grupni trening", start, 60, 8, None)
    db.book(ivan, sid)
    # the termin's week: on a Saturday and a Sunday that is the next one, and
    # the calendar opens on the running week (the suite ran on Saturday
    # 28.11.2026 and missed the termin's row)
    week = {"week": (start.date() - timedelta(days=start.weekday())).isoformat()}
    new = {"raspored.head.title": "Termini tjedna", "raspored.termin.cancel": "Ne dolazim",
           "raspored.trainer.roster": "Popis", "raspored.confirm.cancel_title": "Otkazati termin?",
           "raspored.sheet.booked": "Tvoj termin", "auth.email": "E-pošta", "auth.login.submit": "Uđi",
           "auth.signup.name_placeholder": "npr. Ana", "app.confirm.go": "Da, sigurno", "player.step.save": "Spremi seriju",
           "player.rest.go": "Idemo", "dan.edit": "Promijeni trening", "kraj.note_placeholder": "Kako je bilo?",
           "period.month": "Po mjesecu", "profil.form.save": "Spremi sve"}
    t = client_for("trener@test.local")
    for key, text in new.items():
        assert t.post(f"/copy/{key}", data={"text": text}).json()["text"] == text, key
    guest, ci = TestClient(app), client_for("ivan@test.local")
    login, landing, signup = guest.get("/login").text, guest.get("/").text, guest.get("/signup").text
    assert '<label for="page-email"><span class="t">E-pošta</span></label>' in login and "Uđi" in reader(login)
    window = landing.split('<dialog id="authDlg"', 1)[1].split("</dialog>", 1)[0]       # the window, the same slots
    assert '<label for="al-email"><span class="t">E-pošta</span></label>' in window and '<span class="t">Uđi</span>' in window
    assert window.count('placeholder="npr. Ana"') == 1                             # and the page's, beside its window's
    assert signup.count('placeholder="npr. Ana"') == 2
    assert "Po mjesecu" in reader(landing)                                             # the Mjesečno / Godišnje switch
    mine = ci.get("/raspored", params=week).text
    assert "Termini tjedna" in reader(mine) and "Ne dolazim" in reader(mine) and "Popis" not in reader(mine)
    assert 'data-confirm-title="Otkazati termin?"' in mine and 'BOOKED = "Tvoj termin"' in mine
    assert '|| "Da, sigurno"' in mine and 'data-copy="' not in mine                   # base.html's confirm: its default
    theirs = t.get("/raspored", params=week).text                                     # the trainer's variant
    assert spans(theirs, "raspored.head.title") == ["Termini tjedna"] and "Popis" in spans(theirs, "raspored.trainer.roster")
    assert "Ne dolazim" not in theirs
    step = ci.get(ci.post(f"{d['base']}/kreni", follow_redirects=False).headers["location"]).text
    assert '<button type="submit" class="btn pl-save"><span class="t">Spremi seriju</span></button>' in step
    assert 'GO = "Idemo"' in step
    kraj = ci.get(f"{d['base']}/kraj").text
    assert 'placeholder="Kako je bilo?"' in kraj
    day = t.get(d["base"]).text
    assert spans(day, "dan.edit") == ["Promijeni trening"] and "Promijeni trening" not in ci.get(d["base"]).text
    profil = ci.get("/profil").text
    assert '<button type="submit" class="btn-signal"><span class="t">Spremi sve</span></button>' in profil
    tekstovi = t.get("/tekstovi").text                                                # and on /tekstovi, the editor's span
    assert all(text in spans(tekstovi, key) for key, text in new.items())


def test_an_emptied_optional_member_text_prints_no_element():
    """An emptied optional text is nothing for a reader, nor its element:
    one on each page (the raspored's next termin's kicker, the online list's
    lead, an empty programme's line, a day's state line, the player's kicker, the finish screen's, the
    leave dialog's lead, the profile's lead, the login page's, the install
    banner's, a plan's kicker, prehrana's, the landing's featured chip). The
    editor keeps each element around his empty box, marked data-opt, which
    base.html takes away outside edit mode."""
    make_user("trener@test.local", is_trainer=True)
    ivan = online_member("ivan@test.local")
    d = online_day()
    db.book(ivan, db.add_oneoff_session("Grupni trening", datetime.now(config.TZ) + timedelta(days=2), 60, 8, None))
    t = client_for("trener@test.local")
    emptied = {"raspored.next.kicker": 'class="sec-kicker" id="ntKicker"', "treninzi.head.lead": '<p class="hint">',
               "dan.state.new": '<p class="dx-state">', "player.step.kicker": '<p class="pl-eyebrow"><span>',
               "kraj.kicker_done": 'class="kr-eyebrow"', "leave.lead_player": '<p class="fb-lead"',
               "profil.head.lead": "</h1>\n<p", "auth.login.lead": '<p class="hint" style="margin-bottom:22px;">',
               "app.install.lead": 'class="hint a2hs-lead"', "clanarina.plan.kicker": '<div class="pc-kicker">',
               "prehrana.kicker": 'class="sec-kicker"', "landing.offer.featured": 'class="featured-tag"',
               "program.empty": '<p class="hint">'}
    for key in emptied:
        assert t.post(f"/copy/{key}", data={"text": ""}).json()["text"] == "", key
    ci, guest = client_for("ivan@test.local"), TestClient(app)
    empty = db.create_program("Prazan program", None, "srednja", "cijelo")     # a programme with no day
    day = ci.get(d["base"]).text
    step = ci.get(ci.post(f"{d['base']}/kreni", follow_redirects=False).headers["location"]).text
    pages = {"raspored.next.kicker": ci.get("/raspored").text, "treninzi.head.lead": ci.get("/treninzi").text,
             "dan.state.new": day, "player.step.kicker": step, "kraj.kicker_done": ci.get(f"{d['base']}/kraj").text,
             "leave.lead_player": step.split('<dialog id="leaveDlg"', 1)[1].split("</dialog>", 1)[0],
             "profil.head.lead": ci.get("/profil").text,
             "auth.login.lead": guest.get("/login").text, "app.install.lead": ci.get("/prehrana").text,
             "clanarina.plan.kicker": ci.get("/moja-clanarina").text, "prehrana.kicker": guest.get("/prehrana").text,
             "landing.offer.featured": guest.get("/").text, "program.empty": ci.get(f"/treninzi/{empty}").text}
    for key, page in pages.items():
        assert emptied[key] not in page, key
        assert " data-opt>" not in page and 'data-copy="' not in page, key
    assert '<p class="dx-state">' not in day and "Kreni" in reader(day)                # no state line, its way in stays
    assert '<p class="pl-eyebrow"> <span class="pl-chip">1/4</span>' in step           # the counter keeps its place
    editor = t.get(d["base"]).text                                                     # the editor: his box, marked
    assert '<p class="dx-state" data-opt><span class="ed t" data-copy="dan.state.new"' in editor
    assert "body:not(.editing) [data-opt]:has(.ed:empty) { display: none; }" in editor


def test_the_texts_page_is_staffs_and_lists_every_plain_text():
    """/tekstovi (Admin ▾ → Tekstovi, 25.11.2026; the admin's Sadržaj → Tekstovi since 28.11.2026): a guest goes to log in, a
    client is refused (403, as on any staff page); the trainer gets every
    plain slot's span once, but the card payments' while those are off
    (copy.CARD_TEXTS, 30.11.2026: no word of a kartica; with Stripe's keys
    they are back), page by page in the nav's order under its h2
    (copy.text_pages), "Otvori stranicu →" beside the h2 of a page he can
    open, the lists' line under the landing's, the upitnik's and the
    guide's, each area under its caption (h3), every row its label over its
    text, "(prazno)" beside each for an emptied one; no list, table, switch
    or photo among them. Its tab is lit there (Sadržaj), its item current. Each
    "Otvori stranicu →" leads to a page the trainer opens."""
    make_user("ivan@test.local", plans=("grupni",)); make_user("trener@test.local", is_trainer=True)
    r = TestClient(app).get("/tekstovi", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"
    assert client_for("ivan@test.local").get("/tekstovi").status_code == 403
    t = client_for("trener@test.local")
    page = t.get("/tekstovi").text
    tx = page.split('<div class="tx">', 1)[1].split("</main>", 1)[0]                # the list (base.html's dialogs aside)
    every = [k for k, s in copy.SLOTS.items() if type(s) is copy.Slot]
    assert {"clanarina.subscribe", "clanarina.to_card.go", "clanarina.portal"} <= copy.CARD_TEXTS <= set(every)
    assert not any(f'data-copy="{key}"' in tx for key in copy.CARD_TEXTS)
    assert "gotovin" not in tx.lower() and not re.search(r"karticom|na karticu\b", tx.lower())
    listed = copy.text_pages(False)
    assert [(p, a, k) for p, _, _, areas in listed for a, keys in areas for k in keys] == [
        (p, a, k) for p, _, _, areas in copy.TEXT_PAGES for a, keys in areas for k in keys if k not in copy.CARD_TEXTS]
    assert copy.text_pages(True) == copy.TEXT_PAGES
    plain = [k for k in every if k not in copy.CARD_TEXTS]
    assert all(tx.count(f'data-copy="{key}"') == 1 for key in plain)
    assert not any(f'data-copy="{key}"' in tx for key, s in copy.SLOTS.items() if type(s) is not copy.Slot)
    assert re.findall(r'<h2 id="tx-\d+">([^<]*)</h2>', page) == [p for p, *_ in listed]
    opens = re.findall(r'<a class="act" href="([^"]+)">Otvori stranicu →</a>', page)
    assert opens == [href for _, href, *_ in listed if href]
    assert all(t.get(href).status_code == 200 for href in opens)
    assert page.count('<p class="tx-lists">Liste, tablice i kartice uređuju se na samoj stranici.</p>') == 4
    assert [unescape(h) for h in re.findall(r"<h3>([^<]*)</h3>", tx)] == [a for *_, areas in listed for a, _ in areas]
    rows = re.findall(r'<div class="tx-row"><dt>([^<]*)</dt><dd><span class="ed t" data-copy="([^"]+)"', tx)
    assert [key for _, key in rows] == [k for *_, areas in listed for _, keys in areas for k in keys]
    assert all(unescape(label) == copy.SLOTS[key].label for label, key in rows)
    assert tx.count('<span class="tx-empty">(prazno)</span>') == len(plain)
    nav = page.split("</header>", 1)[0]
    assert re.search(r'id="sadrzajBtn" class="navbtn menu-btn on"', nav)
    assert '<a href="/tekstovi" role="menuitem" aria-current="page">' in nav
    assert '<span class="t">' not in tx                                              # every text the editor's span


# ---------- the layout, measured in a browser ----------
#
# No slot has a design limit since 16.10.2026 (src/qmt/copy.py): the copy
# comes first, and a design pass fits the boxes to it once it is final. So
# this proves no design at a limit; it proves the net under the texts. Long
# texts (300 characters, lists of 12 items of 60, the extra lines 12 of 300
# characters, the hours' table 12 rows of 300-character cells, its ✕s too in
# edit mode) and line breaks may make a box tall, but nothing may widen a
# page or leave the topbar's pill, an editable span never changes a font,
# nothing is cut by a box that hides its overflow, and the cards' prices
# stay level across each row. The first announcement sits on a photo all
# along: a long text makes it taller too.
# A few optional texts are empty in the long walks (fill()): an emptied
# text stays empty since 20.10.2026, and its box goes with it.

WORDS = ("trening snaga pokret zdravlje tehnika grupa trener dvorana program "
         "ravnoteža mobilnost izdržljivost oporavak sprava").split()

LONG, ITEMS, ITEM = 300, 12, 60     # a long text; a list of 12 items, 60 characters each
LINES = "Male grupe do 8 polaznika.\nIndividualni rad 1:1.\nPovratak nakon ozljede."   # a text in three lines
PHOTO_NAME = "aktualno-1-0123456789abcdef.jpg"                     # the first announcement's photo (fill())
IPHONE = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
          "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")   # the install banner's iOS steps


def words(n: int) -> str:
    """n characters of real-looking words."""
    out, i = "", 0
    while len(out) < n:
        out = f"{out} {WORDS[i % len(WORDS)]}".strip(); i += 1
    out = out[:n]
    return out[:-1] + "x" if out.endswith(" ") else out


@pytest.fixture(scope="module")
def server():
    import uvicorn
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=8111, log_level="warning", lifespan="off"))
    th = threading.Thread(target=srv.run, daemon=True); th.start()
    for _ in range(100):
        try:
            if httpx.get("http://127.0.0.1:8111/healthz", timeout=1).status_code == 200:
                break
        except Exception:
            time.sleep(0.1)
    yield "http://127.0.0.1:8111"
    srv.should_exit = True; th.join(timeout=5)


MEASURE = r"""(strict) => {
  const vis = el => { const cs = getComputedStyle(el); return cs.display !== 'none' && cs.visibility !== 'hidden' && el.getBoundingClientRect().width > 0; };
  const px = v => parseFloat(v) || 0, out = {problems: []};
  const de = document.documentElement;
  if (de.scrollWidth - de.clientWidth > 0) out.problems.push(`page overflows by ${de.scrollWidth - de.clientWidth}px`);
  for (const el of document.querySelectorAll('main *')) {
    if (!vis(el)) continue; const cs = getComputedStyle(el);
    if (cs.overflowX === 'auto' || cs.overflowX === 'scroll') continue;
    if (el.scrollWidth - el.clientWidth > 2 && el.clientWidth > 0) out.problems.push(`${el.tagName.toLowerCase()}.${(el.className || '').toString().slice(0, 30)} overflows its box by ${el.scrollWidth - el.clientWidth}px`);
  }
  const tb = document.querySelector('.topbar');
  if (tb) { const cs = getComputedStyle(tb), r = tb.getBoundingClientRect(), l = r.left + px(cs.borderLeftWidth) + px(cs.paddingLeft), rr = r.right - px(cs.borderRightWidth) - px(cs.paddingRight);
    for (const k of [...tb.children].filter(k => vis(k) && getComputedStyle(k).position !== 'absolute')) { const b = k.getBoundingClientRect(); if (b.right - rr > 0.5 || l - b.left > 0.5) out.problems.push('topbar child leaves the pill'); } }
  // typography: an editable span never changes the font of what it sits in
  // (a flag's toggle and a photo's pills are buttons of their own, not texts)
  for (const el of document.querySelectorAll('[data-copy]:not(.ed-flag):not(.ed-img):not(.ed-img-x)')) { const a = getComputedStyle(el), b = getComputedStyle(el.parentElement);
    if (a.fontFamily !== b.fontFamily || a.fontSize !== b.fontSize || a.fontWeight !== b.fontWeight) out.problems.push(`${el.dataset.copy} changes the font`); }
  // nothing is cut: a text (span.t, every viewer's, editor or not) never
  // reaches past an ancestor that hides its overflow. The one clamp on
  // purpose is the photo card's caption (.stage .copy, landing.html): what is
  // in it counts as far as it shows, and the caption must sit in the card.
  const hides = cs => ['hidden', 'clip'].includes(cs.overflowX) || ['hidden', 'clip'].includes(cs.overflowY);
  for (const el of document.querySelectorAll('span.t')) {
    if (!vis(el)) continue;
    let {left: l, top: t, right: r, bottom: b} = el.getBoundingClientRect();
    for (let a = el.parentElement; a; a = a.parentElement) {
      if (!hides(getComputedStyle(a))) continue;
      const box = a.getBoundingClientRect();
      if (a.matches('.stage .copy')) { l = Math.max(l, box.left); t = Math.max(t, box.top); r = Math.min(r, box.right); b = Math.min(b, box.bottom); continue; }
      if (l < box.left - 1 || t < box.top - 1 || r > box.right + 1 || b > box.bottom + 1) {
        const what = el.dataset.copy || `${el.parentElement.tagName.toLowerCase()}.${el.parentElement.className}`;
        out.problems.push(`${what} "${el.textContent.slice(0, 12)}…" is cut by ${a.tagName.toLowerCase()}.${(a.className || '').toString().slice(0, 30)}`); break; }
    }
  }
  if (!strict) return out;      // one unbreakable word: it may wrap anywhere, it must only never widen or be cut
  // rows of cards: the prices sit level across each row. A price is text the
  // owner may make any length, so it may wrap: it is measured at its bottom
  // edge, which the foot pinned to the bottom of a landing card keeps level
  // whatever is typed (a card raised by a transform on purpose is measured
  // as if it were not)
  const ty = el => { const m = getComputedStyle(el).transform.match(/matrix\(([^)]+)\)/); return m ? px(m[1].split(',')[5]) : 0; };
  // a tier card holds a monthly and a yearly price; the one shown is measured
  const price = card => [...card.querySelectorAll('.price')].find(vis);
  for (const sel of ['.offer', '.plan']) { const rows = {};
    for (const card of document.querySelectorAll(sel)) { const top = Math.round((card.getBoundingClientRect().top - ty(card)) / 20); (rows[top] ||= []).push(Math.round(price(card).getBoundingClientRect().bottom - ty(card))); }
    for (const bottoms of Object.values(rows)) if (Math.max(...bottoms) - Math.min(...bottoms) > 1) out.problems.push(`${sel} prices not level: ${bottoms.join(', ')}`); }
  return out;
}"""

# A dialog or a fixed bar (25.11.2026: the login window, the osvrt prompt, the
# confirm dialog, the install banner, the sheet, the leave dialog; MEASURE's
# element walk is main's): shown, it stays inside the screen, and nothing in
# it overflows its box or leaves it sideways.
DIALOG = r"""(sel) => {
  const d = document.querySelector(sel); if (!d) return [`${sel}: none`];
  const r = d.getBoundingClientRect(), out = [];
  if (!r.width || getComputedStyle(d).display === 'none') return [`${sel}: not shown`];
  if (r.left < -1 || r.right > innerWidth + 1) out.push(`${sel} leaves the screen: ${Math.round(r.left)}–${Math.round(r.right)}px`);
  for (const el of d.querySelectorAll('*')) {
    const cs = getComputedStyle(el), b = el.getBoundingClientRect();
    if (cs.display === 'none' || !b.width || cs.overflowX === 'auto' || cs.overflowX === 'scroll') continue;
    const what = `${el.tagName.toLowerCase()}.${(el.className || '').toString().slice(0, 30)}`;
    if (el.scrollWidth - el.clientWidth > 2 && el.clientWidth > 0) out.push(`${sel} ${what} overflows its box by ${el.scrollWidth - el.clientWidth}px`);
    if (b.right > r.right + 1 || b.left < r.left - 1) out.push(`${sel} ${what} leaves it`);
  }
  return out;
}"""

# The landing's two offer sections, each a row of cards (.swipe-row): the three
# online tiers and the gym's two (its rows, as the migration leaves them; the
# editor's third is GYM's, below). On a wide screen the tiers are three columns
# and the gym two; below 900px each is a swipe row of cards 92% as wide as its
# content (a card and a sliver of the next, the owner's call of 17.10.2026)
# with a dot per card (made by the script, so the count and the labels follow
# the cards), and starts on its featured card, centred, with that card's dot
# lit: the tiers on QMove PRO in the middle, the gym (no featured card) on its
# first. The shown prices are level across a row either way, at their bottom
# edge as in MEASURE (the featured tier hangs 16px past its neighbours on a
# desktop, so the row check above can miss it; this one cannot). No card
# carries a MojiMakrosi add-on line (the gym's since 20.10.2026, the tiers'
# since 21.10.2026).
LANDING = r"""([w, strict]) => {
  const vis = el => { const cs = getComputedStyle(el); return cs.display !== 'none' && cs.visibility !== 'hidden' && el.getBoundingClientRect().width > 0; };
  const out = [], top = el => el.getBoundingClientRect().top, price = card => [...card.querySelectorAll('.price')].find(vis);
  const level = (cards, what) => { if (!strict) return;       // one unbreakable word: it only must not widen
    const b = cards.map(c => Math.round(price(c).getBoundingClientRect().bottom));
    if (Math.max(...b) - Math.min(...b) > 1) out.push(`${what} prices not level: ${b.join(', ')}`); };
  // [section, cards, name, how far a card may stand out of the row on a desktop, the card a phone starts on]
  for (const [sec, n, what, slack, first] of [['#usluge', 3, 'tier', 17, 1], ['#dvorana', 2, 'gym', 1, 0]]) {
    const row = document.querySelector(`${sec} .swipe-row`), cards = row ? [...row.children] : [];
    const dots = [...document.querySelectorAll(`${sec} .dots button`)].filter(vis);
    if (cards.length !== n || !cards.every(c => c.classList.contains('offer'))) { out.push(`${cards.length} ${what} cards`); continue; }
    const addons = cards.filter(c => c.querySelector('.addon')).length;
    if (addons) out.push(`${addons} of the ${n} ${what} cards carry an add-on line`);
    if (w < 900) {
      if (getComputedStyle(row).overflowX !== 'auto' || row.scrollWidth <= row.clientWidth) out.push(`the ${what} cards do not scroll sideways`);
      const snaps = cards.filter(c => getComputedStyle(c).scrollSnapAlign.includes('center'));
      if (snaps.length !== n) out.push(`${snaps.length} ${what} cards snap`);
      const rcs = getComputedStyle(row), room = row.clientWidth - parseFloat(rcs.paddingLeft) - parseFloat(rcs.paddingRight);
      cards.forEach((c, i) => { const cw = c.getBoundingClientRect().width;
        if (Math.abs(cw - .92 * room) > 1) out.push(`${what} card ${i + 1} is ${Math.round(cw)}px, not 92% of its row's ${Math.round(room)}px`); });
      if (dots.length !== n) out.push(`${dots.length} dots under the ${what} cards`);
      dots.forEach((d, i) => { const r = d.getBoundingClientRect();
        if (r.width < 32 || r.height < 32) out.push(`a ${what} dot is ${r.width}x${r.height}`);
        if (d.getAttribute('aria-label') !== `Kartica ${i + 1} od ${n}`) out.push(`${what} dot ${i + 1} says "${d.getAttribute('aria-label')}"`); });
      const lit = dots.findIndex(d => d.getAttribute('aria-current') === 'true');
      if (lit !== first) out.push(`the ${what} row starts on card ${lit + 1}, not ${first + 1}`);
      if (first) { const g = row.getBoundingClientRect(), r = cards[first].getBoundingClientRect(), off = r.left + r.width / 2 - (g.left + g.width / 2);
        if (!cards[first].classList.contains('featured')) out.push(`${what} card ${first + 1} is not the featured one`);
        if (Math.abs(off) > 4) out.push(`the featured ${what} card is ${Math.round(off)}px off its row's centre`); }
    } else {
      if (dots.length) out.push(`dots under the ${what} cards on a wide screen`);
      const cols = new Set(cards.map(c => Math.round(c.getBoundingClientRect().left))).size;
      if (cols !== n) out.push(`the ${what} cards are in ${cols} columns`);
      const t = cards.map(top); if (Math.max(...t) - Math.min(...t) > slack) out.push(`the ${what} cards are not one row: ${t.join(', ')}`);
    }
    level(cards, what);
  }
  return out;
}"""

# The announcements (#aktualno, in the hero), the two the migration leaves,
# both on in every walk (fill() leaves the switches alone), the first over a
# photo. One card per view at every
# width: a scroller whose card is as wide as its content box, the second card
# on the same line one content width and one gap further (none of it in
# view), a dot per card under it (32px or more, labelled), the first lit on
# load. Below 900px the row is exactly as wide as the screen (it runs to the
# edges like the tiers' row; the hero keeps its gutter for the rest). From
# 900px the card is the hero's column, at most 1100px (the row's border box is
# wider by the padding that keeps the card's shadow), and exactly 1100px at
# 1280px. At every width the card is as wide as the photo under it, and the
# two are one height, so the row does not change height as they change.
# one_line: from 900px a plain card is one line again (chip, title over when,
# the text taking the room, the link at the right end), so its text sits on
# its title's line: their middles level, as the strip centres what is on a
# line. Checked with the default texts only: the 300-character ones wrap
# every piece onto a line of its own, as they should.
AKTUALNO = r"""([w, oneLine]) => {
  const vis = el => { const cs = getComputedStyle(el); return cs.display !== 'none' && cs.visibility !== 'hidden' && el.getBoundingClientRect().width > 0; };
  const out = [], row = document.querySelector('#aktualno');
  if (!row) return ['no announcements'];
  const cards = [...row.querySelectorAll('.event')].filter(vis), dots = [...document.querySelectorAll('#aktualno + .dots button')].filter(vis);
  if (cards.length !== 2) out.push(`${cards.length} announcements shown`);
  const hs = cards.map(c => c.getBoundingClientRect().height);
  if (Math.max(...hs) - Math.min(...hs) > 1) out.push(`the announcements are not one height: ${hs.map(Math.round).join(', ')}`);
  const cs = getComputedStyle(row), r = row.getBoundingClientRect(), box = cards.map(c => c.getBoundingClientRect());
  const room = row.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight), gap = parseFloat(cs.columnGap) || 0;
  if (!row.classList.contains('swipe-row') || cs.overflowX !== 'auto' || row.scrollWidth <= row.clientWidth) out.push('the announcements are not a scroller');
  box.forEach((b, i) => { if (Math.abs(b.width - room) > 1) out.push(`announcement ${i + 1} is ${b.width}px wide, its row's content ${room}px`); });
  if (box.length === 2) {
    if (Math.abs(box[0].top - box[1].top) > 1) out.push(`the announcements are not on one line: ${box[0].top}, ${box[1].top}`);
    if (Math.abs(box[1].left - box[0].left - (room + gap)) > 1)
      out.push(`the second announcement is ${box[1].left - box[0].left}px after the first, not one per view (${room} + ${gap})`);
    if (box[1].left < r.right - 1) out.push(`${Math.round(r.right - box[1].left)}px of the second announcement show beside the first`);
  }
  const photo = document.querySelector('.stage').getBoundingClientRect();
  if (box.length && (Math.abs(box[0].left - photo.left) > 1 || Math.abs(box[0].right - photo.right) > 1))
    out.push(`the announcement (${box[0].left}-${box[0].right}) is not as wide as the photo under it (${photo.left}-${photo.right})`);
  if (dots.length !== 2) out.push(`${dots.length} dots under the announcements`);
  dots.forEach((d, i) => { const b = d.getBoundingClientRect();
    if (b.width < 32 || b.height < 32) out.push(`an announcement dot is ${b.width}x${b.height}`);
    if (d.getAttribute('aria-label') !== `Kartica ${i + 1} od 2`) out.push(`announcement dot ${i + 1} says "${d.getAttribute('aria-label')}"`); });
  const lit = dots.findIndex(d => d.getAttribute('aria-current') === 'true');
  if (lit !== 0) out.push(`the announcements start on card ${lit + 1}, not 1`);
  if (w < 900) {
    if (Math.abs(r.width - innerWidth) > 1 || Math.abs(r.left) > 1) out.push(`the announcements' row is ${r.width}px wide at ${r.left}, the screen ${innerWidth}px`);
  } else {
    if (room > 1100.5) out.push(`an announcement is ${room}px wide, past the hero's 1100px column`);
    if (w >= 1280) box.forEach((b, i) => { if (Math.abs(b.width - 1100) > 1) out.push(`announcement ${i + 1} is ${b.width}px wide, not the column's 1100px`); });
    if (oneLine) for (const c of cards.filter(c => !c.classList.contains('has-img'))) {
      const mid = sel => { const b = c.querySelector(sel).getBoundingClientRect(); return (b.top + b.bottom) / 2; };
      if (Math.abs(mid('.text') - mid('.head')) > 2) out.push("a plain announcement's text is not on its title's line");
    }
  }
  return out;
}"""

# The first announcement over a photo (fill() gives it one, written into this
# test's own MEDIA_DIR). The photo loaded (so the server thread read the same
# patched config) and covers the card; every text, the chip and the link sit
# inside the card, which a long text makes taller: nothing in it is clamped,
# unlike the stage's caption (MEASURE allows no cut here). A column at every
# width, at least its min-height tall (300px; from 900px a wide banner's
# 320px): the chip at the top, then the title, the text and the link, which
# sits at the bottom. The type is white.
PHOTO = r"""() => {
  const out = [], card = document.querySelector('#aktualno .event.has-img'), box = el => el.getBoundingClientRect();
  if (!card) return ['no announcement over a photo'];
  if (!card.hasAttribute('data-photo')) out.push('the photo card carries no data-photo');
  const img = card.firstElementChild, c = box(card), cs = getComputedStyle(card);
  if (!img || !img.matches('img.bg')) return [...out, "the photo is not the card's first child"];
  if (!img.complete || !img.naturalWidth) out.push(`the photo did not load: ${img.getAttribute('src')}`);
  const r = box(img), at = b => [b.left, b.top, b.width, b.height].map(Math.round).join(',');
  if (['left', 'top', 'right', 'bottom'].some(k => Math.abs(r[k] - c[k]) > 1)) out.push(`the photo (${at(r)}) does not cover its card (${at(c)})`);
  if (c.height < (innerWidth < 900 ? 300 : 320) - 1) out.push(`the photo card is ${Math.round(c.height)}px tall`);
  for (const el of card.querySelectorAll('span.t, .tag, .act')) { const b = box(el);
    if (b.width && (b.left < c.left - 1 || b.top < c.top - 1 || b.right > c.right + 1 || b.bottom > c.bottom + 1))
      out.push(`"${el.textContent.trim().slice(0, 12)}…" leaves the photo card`); }
  const [tag, head, text, foot] = ['.tag', '.head', '.text', '.foot'].map(s => box(card.querySelector(s)));
  if (Math.abs(tag.top - c.top - parseFloat(cs.paddingTop)) > 2) out.push(`the photo card's chip is ${Math.round(tag.top - c.top)}px from its top`);
  if (Math.abs(c.bottom - parseFloat(cs.paddingBottom) - foot.bottom) > 2) out.push(`the photo card's link is ${Math.round(c.bottom - foot.bottom)}px from its bottom`);
  if (!(tag.bottom <= head.top + 1 && head.bottom <= text.top + 1 && text.bottom <= foot.top + 1))
    out.push("the photo card is not a column of chip, title, text and link");
  // the room is above the title (its auto margin), not in a text box grown under the words
  const words = card.querySelector('.text span.t');
  if (words && text.bottom - words.getBoundingClientRect().bottom > 4) out.push("the photo card's text box grows: its title is not at the bottom");
  for (const s of ['h2', '.when']) if (getComputedStyle(card.querySelector(s)).color !== 'rgb(255, 255, 255)') out.push(`the photo card's ${s} is not white`);
  return out;
}"""

# The announcements in edit mode (add_drop, with three cards; the ↑ / ↓
# walk, with five): one under the other, the page and the hero no wider
# than the screen, nothing in the row or in "+ Dodaj najavu" wider than its
# box, and nothing in a card (its texts, its link, its pills, ↑ / ↓ among
# them) outside it. Scoped to them: MEASURE in edit
# mode would also count the lists' ✕, which hangs 6px past its item on
# purpose (base.html, .ed-x).
EDIT_ROW = r"""() => {
  const vis = el => el.getClientRects().length > 0 && getComputedStyle(el).visibility !== 'hidden';
  const de = document.documentElement, hero = document.querySelector('.hero-inner'), out = [];
  const cards = [...document.querySelectorAll('#aktualno .event')].filter(vis), box = el => el.getBoundingClientRect();
  if (!cards.every((c, i) => !i || box(c).top >= box(cards[i - 1]).bottom - 1)) out.push('the cards are not one under the other');
  if (de.scrollWidth - de.clientWidth > 0) out.push(`the page overflows by ${de.scrollWidth - de.clientWidth}px`);
  if (hero.scrollWidth - hero.clientWidth > 0) out.push(`the hero overflows by ${hero.scrollWidth - hero.clientWidth}px`);
  for (const el of document.querySelectorAll('#aktualno *, .ed-add-ann *')) {
    if (!vis(el) || ['auto', 'scroll'].includes(getComputedStyle(el).overflowX)) continue;
    if (el.scrollWidth - el.clientWidth > 2 && el.clientWidth > 0)
      out.push(`${el.tagName.toLowerCase()}.${el.className} overflows its box by ${el.scrollWidth - el.clientWidth}px`);
  }
  for (const card of cards) { const c = box(card);
    for (const el of card.querySelectorAll('span.t, .tag, .act, .ed-flag, .ed-img, .ed-img-x, .ed-ann-x > button, .ed-mv')) {
      if (!vis(el)) continue; const b = box(el);
      if (b.left < c.left - 1 || b.right > c.right + 1 || b.top < c.top - 1 || b.bottom > c.bottom + 1)
        out.push(`"${el.textContent.trim().slice(0, 12)}…" leaves its card`);
    }
  }
  return out;
}"""

# The gym's cards (#dvorana; rows since 20.10.2026), n of them shown, measured
# with the default texts (a price is one line, so their tops can be compared).
# From 900px rows of min(n, 3) cards, two for four (30.11.2026), each at most
# 380px: two cards the 760px they always were, three as wide as the tiers'
# row; centred, a short last row too, every card of one width, the shown
# prices' tops level in each row. Below 900px the swipe row: every
# card 92% of the row's content, a sliver of the next in view, a dot per card
# (none for one). Never wider than the page.
GYM = r"""(n) => {
  const vis = el => { const cs = getComputedStyle(el); return cs.display !== 'none' && cs.visibility !== 'hidden' && el.getBoundingClientRect().width > 0; };
  const out = [], row = document.querySelector('#dvorana .gym-grid'), de = document.documentElement, box = el => el.getBoundingClientRect();
  if (!row) return ['no gym row'];
  const cards = [...row.children].filter(vis), price = c => [...c.querySelectorAll('.price')].find(vis);
  if (cards.length !== n) out.push(`${cards.length} gym cards shown, not ${n}`);
  if (de.scrollWidth - de.clientWidth > 0) out.push(`the page overflows by ${de.scrollWidth - de.clientWidth}px`);
  if (innerWidth >= 900) {
    const cols = n === 4 ? 2 : Math.min(n, 3), at = {};
    for (const c of cards) (at[Math.round(box(c).top)] ||= []).push(box(c));
    const got = Object.values(at).map(a => a.length).join('+'), full = Math.floor(n / cols), short = n % cols;
    const plan = [...Array(full).fill(cols), ...(short ? [short] : [])].join('+');
    if (got !== plan) out.push(`the gym cards are in rows of ${got}, not ${plan}`);
    for (const a of Object.values(at)) {
      const mid = (a[0].left + a[a.length - 1].right) / 2;
      if (Math.abs(mid - de.clientWidth / 2) > 1) out.push(`a row of ${a.length} gym cards is ${Math.round(mid - de.clientWidth / 2)}px off the centre`);
    }
    const widths = cards.map(c => box(c).width);
    if (Math.max(...widths) - Math.min(...widths) > 1) out.push(`the gym cards are ${widths.map(Math.round).join(', ')}px wide`);
    const r = box(row), want = Math.min(cols * 380, row.parentElement.clientWidth);
    if (Math.abs(r.width - want) > 1) out.push(`the gym row is ${r.width}px wide, not ${want}px`);
    if (Math.abs(r.left + r.width / 2 - de.clientWidth / 2) > 1) out.push(`the gym row is not centred: ${r.left}-${r.right}`);
    const rows = {};
    for (const c of cards) (rows[Math.round(box(c).top)] ||= []).push(box(price(c)).top);
    for (const tops of Object.values(rows))
      if (Math.max(...tops) - Math.min(...tops) > 1) out.push(`the gym prices' tops are not level: ${tops.map(Math.round).join(', ')}`);
  } else {
    const cs = getComputedStyle(row), room = row.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
    cards.forEach((c, i) => { const w = box(c).width;
      if (Math.abs(w - .92 * room) > 1) out.push(`gym card ${i + 1} is ${Math.round(w)}px, not 92% of its row's ${Math.round(room)}px`); });
    if (cards.length > 1 && box(row).right - box(cards[1]).left < 8) out.push('no sliver of the second gym card in view');
    const dots = [...document.querySelectorAll('#dvorana .dots button')].filter(vis);
    if (dots.length !== (n > 1 ? n : 0)) out.push(`${dots.length} dots under ${n} gym cards`);
  }
  return out;
}"""

# The gym's cards in edit mode on a phone: one under the other, each the
# row's width, a grid that does not scroll, no dots; the switch and "Obriši
# karticu" side by side at a card's top, and nothing of a card outside it;
# "+ Dodaj karticu" under them; nothing wider than the page.
GYM_EDIT = r"""() => {
  const vis = el => el.getClientRects().length > 0 && getComputedStyle(el).visibility !== 'hidden';
  const out = [], row = document.querySelector('#dvorana .gym-grid'), de = document.documentElement, box = el => el.getBoundingClientRect();
  const cards = [...row.children].filter(vis), cs = getComputedStyle(row);
  const room = row.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
  if (cs.display !== 'grid' || row.scrollWidth > row.clientWidth) out.push(`the gym row is ${cs.display}, ${row.scrollWidth - row.clientWidth}px to scroll`);
  if (!cards.every((c, i) => !i || box(c).top >= box(cards[i - 1]).bottom - 1)) out.push('the gym cards are not one under the other');
  cards.forEach((c, i) => { if (Math.abs(box(c).width - room) > 1) out.push(`gym card ${i + 1} is ${box(c).width}px, its row's ${room}px`); });
  if (getComputedStyle(row.nextElementSibling).display !== 'none') out.push('dots under the stacked gym cards');
  if (de.scrollWidth - de.clientWidth > 0) out.push(`the page overflows by ${de.scrollWidth - de.clientWidth}px`);
  for (const c of cards) { const b = box(c), f = c.querySelector('.ed-flag'), x = c.querySelector('.ed-gym-x > button');
    if (!f || !x || !vis(f) || !vis(x)) { out.push("a gym card without its pills"); continue; }
    if (Math.abs(box(f).top - box(x).top) > 1) out.push("a gym card's pills are not side by side");
    for (const el of c.querySelectorAll('.ed-flag, .ed-gym-x > button, span.t')) { if (!vis(el)) continue; const e = box(el);
      if (e.left < b.left - 1 || e.right > b.right + 1 || e.top < b.top - 1 || e.bottom > b.bottom + 1)
        out.push(`"${el.textContent.trim().slice(0, 12)}…" leaves its gym card`); } }
  const add = document.querySelector('#dvorana .ed-add-gym');
  if (!add || !vis(add) || box(add).top < box(row).bottom - 1) out.push('no "+ Dodaj karticu" under the gym cards');
  return out;
}"""

# Mjesečno / Godišnje: a switch under each row (the tiers', the gym's), each
# its own section's choice since 20.10.2026 (the owner: "unlink them"): the
# tiers open on Godišnje, the gym on Mjesečno. Every card of a section shows
# exactly its own switch's price, and each switch says it.
PERIOD = r"""([tiers, gym]) => {
  const vis = el => { const cs = getComputedStyle(el); return cs.display !== 'none' && el.getBoundingClientRect().width > 0; };
  const want = {usluge: tiers, dvorana: gym}, out = [];
  for (const c of document.querySelectorAll('#usluge .offer, #dvorana .offer')) {
    const sec = c.closest('section').id, shown = [...c.querySelectorAll('.price')].filter(vis).map(x => x.dataset.period);
    if (shown.join() !== want[sec]) out.push(`a card in #${sec} shows "${shown.join('+')}" for ${want[sec]}`);
  }
  const switches = [...document.querySelectorAll('.period')], where = switches.map(s => s.closest('section').id);
  if (where.join() !== 'usluge,dvorana') out.push(`switches in: ${where.join(', ')}`);
  for (const sw of switches) {
    const sec = sw.closest('section').id, said = [...sw.querySelectorAll('[aria-selected="true"]')].map(b => b.dataset.period);
    if (said.join() !== want[sec]) out.push(`the #${sec} switch says "${said.join('+')}" for ${want[sec]}`);
  }
  return out;
}"""

# Cjenik's cards (1.12.2026, `services` of his own): every part of a card
# inside it and under the one before, no card over another or past its grid,
# and no row left with a hole: from 700px the group's card is as tall as the
# two rows beside it, so the five plans fill their grid, and two or four
# services stand two to a row.
CARDS = r"""(services) => {
  const box = el => el.getBoundingClientRect(), vis = el => el && el.getClientRects().length > 0 && box(el).width > 0;
  const out = [], cards = [...document.querySelectorAll('.plan')].filter(vis), wide = innerWidth >= 700, three = innerWidth >= 1000;
  if (cards.length !== 8 + services) out.push(`${cards.length} cards`);
  for (const c of cards) {
    const name = c.querySelector('h3').textContent.trim().slice(0, 20), C = box(c);
    const parts = [...c.children].flatMap(x => getComputedStyle(x).display === 'contents' ? [...x.children] : [x])
      .filter(x => vis(x) && getComputedStyle(x).position !== 'absolute');
    parts.forEach((el, i) => { const b = box(el);
      if (b.left < C.left - 1 || b.right > C.right + 1 || b.bottom > C.bottom + 1) out.push(`${el.className || el.tagName} is outside "${name}"`);
      if (i && b.top < box(parts[i - 1]).bottom - 1) out.push(`${el.className || el.tagName} is over the part before it in "${name}"`); });
    const G = box(c.parentElement);
    if (C.left < G.left - 1 || C.right > G.right + 1) out.push(`"${name}" is past its grid`);
  }
  for (const grid of document.querySelectorAll('.plan-grid')) {
    const own = [...grid.children].filter(vis), tall = own[0].classList.contains('featured');
    for (let i = 0; i < own.length; i++) for (let j = i + 1; j < own.length; j++) { const a = box(own[i]), b = box(own[j]);
      if (a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1) out.push(`card ${i + 1} is over card ${j + 1}`); }
    const cols = !wide ? 1 : three && !grid.classList.contains('pairs') ? 3 : 2, lefts = new Set(own.map(x => Math.round(box(x).left)));
    if (lefts.size !== Math.min(cols, own.length)) out.push(`${lefts.size} columns, not ${cols}`);
    if (tall && wide) {
      const last = cols === 3 ? own.slice(3, 5) : [own[2]];
      for (const x of last) if (Math.abs(box(own[0]).bottom - box(x).bottom) > 1) out.push(`the group's card ends ${Math.round(box(own[0]).bottom - box(x).bottom)}px past the row beside it`);
    }
    if (wide && (tall ? own.length === 5 : [2, 4].includes(own.length))) {      // every row is full
      const right = Math.max(...own.map(x => box(x).right)), end = Math.max(...own.map(x => box(x).bottom));
      const foot = own.filter(x => Math.abs(box(x).bottom - end) <= 1).reduce((w, x) => w + box(x).width, 0);
      if (right - box(grid).left - foot - 14 * (cols - 1) > 2) out.push(`its last row is not full: ${Math.round(foot)}px of ${Math.round(right - box(grid).left)}`);
    }
  }
  return out;
}"""

# The opening hours in edit mode (a rows slot, #kontakt): a ✕ per row,
# each in its own cell and a 32px target; the page and the table's column
# no wider than their boxes; nothing of the table (its cells' texts, its ✕s,
# "+ Dodaj red") outside the info card, and no ✕ past the table. Scoped, as
# EDIT_ROW is: MEASURE in edit mode would count the lists' ✕, which hangs
# past its item on purpose.
EDIT_HOURS = r"""() => {
  const vis = el => el.getClientRects().length > 0 && getComputedStyle(el).visibility !== 'hidden';
  const out = [], de = document.documentElement, box = el => el.getBoundingClientRect();
  const table = document.querySelector('#kontakt table[data-rows]');
  if (!table) return ['no hours table for the editor'];
  const card = box(table.closest('.info-card')), col = table.parentElement, edge = box(table).right;
  if (de.scrollWidth - de.clientWidth > 0) out.push(`the page overflows by ${de.scrollWidth - de.clientWidth}px`);
  if (col.scrollWidth - col.clientWidth > 0) out.push(`the hours' column overflows by ${col.scrollWidth - col.clientWidth}px`);
  const rows = table.querySelectorAll('tr').length, xs = [...table.querySelectorAll('.ed-x')].filter(vis);
  if (xs.length !== rows) out.push(`${xs.length} ✕ shown for ${rows} rows`);
  for (const x of xs) { const b = box(x);
    if (b.width < 32 || b.height < 32) out.push(`a row's ✕ is ${b.width}x${b.height}`);
    if (b.right > edge + 1) out.push(`a row's ✕ reaches ${Math.round(b.right - edge)}px past the table`); }
  for (const el of [...table.querySelectorAll('span.t, .ed-x'), ...col.querySelectorAll('.ed-add')].filter(vis)) { const b = box(el);
    if (b.left < card.left - 1 || b.right > card.right + 1 || b.top < card.top - 1 || b.bottom > card.bottom + 1)
      out.push(`"${el.textContent.trim().slice(0, 12)}…" leaves the info card`); }
  return out;
}"""

# The first announcement's text in three lines (LINES): the line breaks show,
# so its span.t is three lines tall, not the one line the same words take
# without them.
EVENT_TEXT = r"""() => {
  const t = document.querySelector('#aktualno .event .text span.t');
  if (!t) return ['no span.t in the first announcement\'s text'];
  const cs = getComputedStyle(t), lh = parseFloat(cs.lineHeight) || parseFloat(cs.fontSize) * 1.2;
  const n = t.getBoundingClientRect().height / lh;
  return n < 2.5 ? [`the three-line announcement text shows as ${n.toFixed(1)} lines`] : [];
}"""

# The extra lines in their places (extra_lines, the default texts, one line
# under PRO's bullets and one under the headline). The hero's: 16px under
# the headline (the old lead's margin), centred as it is, in the kicker's
# muted colour, above the announcements. PRO's: 14px under its bullets (a
# list's margin), above the card's foot, no dot and no gutter (its text
# where the bullets' list starts). Every tier's shown price under its
# lines, and from 900px the three prices' tops level.
PLACED = r"""([w, proText, heroText]) => {
  const vis = el => !!el && el.getClientRects().length > 0 && getComputedStyle(el).visibility !== 'hidden';
  const box = el => el.getBoundingClientRect(), out = [];
  const said = ul => ul ? [...ul.querySelectorAll('span.t')].map(s => s.textContent).join(' | ') : 'none';   // not the editor's ✕
  const h1 = document.querySelector('.hero h1'), hl = document.querySelector('.hero ul.lines'), ev = document.querySelector('#aktualno .event');
  if (!vis(hl) || said(hl) !== heroText) out.push(`the hero's lines: ${said(hl)}`);
  else {
    const l = box(hl), t = box(hl.querySelector('span.t')), h = box(h1);
    if (Math.abs(l.top - h.bottom - 16) > 1) out.push(`the hero's line is ${l.top - h.bottom}px under the headline, not 16`);
    if (l.bottom > box(ev).top - 1) out.push(`the hero's line reaches the announcements: ${l.bottom}, ${box(ev).top}`);
    if (Math.abs((t.left + t.right) / 2 - (h.left + h.right) / 2) > 1) out.push("the hero's line is not centred as the headline is");
    if (getComputedStyle(hl).color !== getComputedStyle(document.querySelector('.hero .kicker')).color) out.push("the hero's line is not muted");
  }
  const cards = [...document.querySelectorAll('#usluge .offer')], price = c => [...c.querySelectorAll('.price')].find(vis);
  const pro = cards[1], lines = pro.querySelector('ul.lines');
  if (!vis(lines) || said(lines) !== proText) out.push(`PRO's lines: ${said(lines)}`);
  else {
    const bullets = box(pro.querySelector('ul:not(.lines)')), l = box(lines), li = lines.querySelector('li');
    if (Math.abs(l.top - bullets.bottom - 14) > 1) out.push(`PRO's line is ${l.top - bullets.bottom}px under its bullets, not 14`);
    if (l.bottom > box(pro.querySelector('.foot')).top + .5) out.push("PRO's line reaches its foot");
    if (getComputedStyle(li, '::before').content !== 'none') out.push("PRO's line has a dot");
    if (Math.abs(box(li.querySelector('span.t')).left - bullets.left) > 1) out.push("PRO's line has a gutter");
  }
  cards.forEach((c, i) => { const l = c.querySelector('ul.lines');
    if (vis(l) && box(price(c)).top < box(l).bottom) out.push(`tier ${i + 1}'s price overlaps its lines`); });
  const tops = cards.map(c => box(price(c)).top);
  if (w >= 900 && Math.max(...tops) - Math.min(...tops) > 1) out.push(`the tiers' prices are not level: ${tops.join(', ')}`);
  return out;
}"""


def test_layout_holds_with_long_texts_and_line_breaks(server):
    pytest.importorskip("playwright")
    from playwright.sync_api import TimeoutError as PlaywrightTimeout, sync_playwright
    trener = make_user("trener@test.local", is_trainer=True); ivan = make_user("ivan@test.local", plans=("grupni",))
    one, two = examples()                             # the landing's two announcements, as the migration leaves them
    CARD = f'[data-image="aktualno.{one}.image"]'     # the first one, in the editor's markup
    _, individualno = gym_examples()                  # and the gym's two cards
    upitnik_examples()                                # and /upitnik's questions
    karton_rows(ivan, member=True); karton_rows(trener, member=False)   # and a karton with every kind of row
    # the member pages (25.11.2026): ana's raspored with termini of every
    # state (hers, free, a 1:1 free and hers, one of a plan she lacks, one
    # the trainer canceled), a termin she still owes an osvrt (the prompt
    # after her login), an online day (its steps: two exercises, two rounds);
    # sara, with no plan, the gates
    ana = online_member("ana@test.local", plans=("grupni", "individualni", "online"))
    make_user("sara@test.local")
    db.create_user("petra@test.local", "petra", auth.hash_password("lozinka123"))   # no profile yet: its welcome
    db.mark_email_verified("petra@test.local")
    member_day = online_day()
    owed = attended(ana, 3)                           # inside its training's window: the prompt asks (26.11.2026)
    # her gym training of it (26.11.2026, build 3; since 27.11.2026 blocks):
    # a Stanica started, a set ticked, rated; an empty Stanica; a Kružni set
    # with its first Krug saved and rated; one of hers made from "Kružni
    # trening" (its Kružni set being set up); and an empty one (the chooser)
    db.reset_gym_templates()
    ana_gym = db.gym_training_for(ana, owed)
    goblet = db.create_exercise("Goblet čučanj u dvorani", "Pete na podu.", "Spust do paralele.", "noge, bučice")
    ana_s1 = db.add_gym_block(ana_gym, ana, "stanica")
    db.set_gym_station(ana_s1, ana, goblet, 3, 10, None, 20, 60, "Polako dolje.")
    db.save_gym_done(ana_s1, ana, [{"reps": 10, "kg": 20.0}])
    db.rate_gym_block(ana_s1, ana, 8)
    ana_s2 = db.add_gym_block(ana_gym, ana, "stanica")
    ana_k = db.add_gym_block(ana_gym, ana, "kruzni")
    rows = [it.id for it in db.gym_training(ana_gym, ana).blocks[2].items]
    db.save_gym_circuit(ana_k, ana, {r: {"exercise_id": goblet if n < 2 else None, "reps": 8, "kg": 20, "seconds": None}
                                     for n, r in enumerate(rows)}, 2, 60)
    db.save_gym_round(ana_k, ana, 1, {r: {"reps": 8, "kg": 20.0} for r in rows[:2]})
    ana_tpl, ana_empty = db.add_gym_outside(ana, config.today()), db.add_gym_outside(ana, config.today())
    db.apply_gym_template(ana_tpl, ana, db.gym_templates()[1].id)
    ana_setup = db.gym_training(ana_tpl, ana).blocks[1].id
    soon = datetime.now(config.TZ).replace(hour=18, minute=0, second=0, microsecond=0) + timedelta(days=2)
    for hours, cap, kind, hers, off in ((0, 8, "grupni", True, False), (1, 8, "grupni", False, False),
                                        (2, 1, "individualni", False, False), (3, 1, "individualni", True, False),
                                        (-2, 8, "rehabilitacija", False, False), (-1, 8, "grupni", True, True)):
        sid = db.add_oneoff_session("Grupni trening", soon + timedelta(hours=hours), 60, cap, None, kind)
        if hers:
            with db.session_scope() as s:
                s.add(Booking(user_id=ana, session_id=sid))
        if off:
            db.set_session_canceled(sid, True)

    # One browser for the whole walk (27.11.2026, the owner: "simpler and
    # faster"): every
    # viewer a context of his own for each width, as before, a phone's with
    # touch and a mobile viewport (never a desktop's resized), and each
    # account logged in through /login once per device kind, its storage
    # state (the session cookie, localStorage) given to the contexts that are
    # that account. A page is measured after its load and its fonts
    # (document.fonts.ready), as it always was after networkidle, whose half
    # second of quiet nothing on a page waits for: every page draws what is
    # measured while it loads (its scripts run as it is parsed, no fetch is
    # in flight after it), and the one picture whose size counts, the
    # announcement's photo, loads eagerly, as part of the load. networkidle
    # stays where the browser moves the page after the load: after a load of
    # an address with a fragment (/#dvorana, /#kontakt, /#aktualno), which
    # it glides to for most of a second (html's scroll-behavior: smooth),
    # after a reload, which settles where it put the page, and on the login
    # pages that focus a field (autofocus) and scroll to it; the walks have
    # always measured those pages that half second later, and what some
    # checks print (the gym prices' tops) is read in the window.
    READY = "() => { localStorage.setItem('qmt-a2hs', 'installed'); localStorage.setItem('qmt-phone', String(Date.now())); }"
    logins, login_errs = {}, []

    def logged_in(email, phone, ready=False):
        """email's storage state after a login through /login, made the first
        time a context of that device kind asks for it. ready: the install
        banner and the phone reminder set out of the way on /login first
        (READY), as karton() and members() log in. The login's page and
        console errors are the test's problems too."""
        key = (email, phone, ready)
        if key not in logins:
            w = 390 if phone else 1280
            ctx = browser.new_context(viewport={"width": w, "height": 900}, has_touch=phone, is_mobile=phone)
            pg = ctx.new_page()
            pg.on("pageerror", lambda e: login_errs.append(f"{email} {w}px: {e}"))
            pg.on("console", lambda m: m.type == "error" and login_errs.append(f"{email} {w}px console: {m.text}"))
            pg.goto(server + "/login")
            if ready:
                pg.evaluate(READY)
            pg.fill("main input[name=email]", email); pg.fill("main input[name=password]", "lozinka123")
            with pg.expect_navigation():
                pg.click("main button[type=submit]")
            logins[key] = ctx.storage_state()
            ctx.close()
        return logins[key]

    def context(w, email=None, ready=False, **kw):
        """A new context at width w (a phone below 600px: touch, a mobile
        viewport), logged in as email when one is given (logged_in)."""
        phone = w < 600
        return browser.new_context(viewport={"width": w, "height": 900}, has_touch=phone, is_mobile=phone,
                                   storage_state=logged_in(email, phone, ready) if email else None, **kw)

    def fill(make):
        for key, slot in copy.SLOTS.items():
            if isinstance(slot, (copy.FlagSlot, copy.ImageSlot)):   # a switch and a photo, not texts
                continue
            if isinstance(slot, copy.ListSlot):         # every list 12 items long: a bullet 60 characters,
                n = LONG if key.endswith(".extra") else ITEM   # an extra line 300 (c.lines: the hero, the cards, the contact)
                db.set_copy(key, copy.dump_items([make(min(slot.max_chars, n))] * min(slot.max_items, ITEMS)), None)
            elif isinstance(slot, copy.RowsSlot):       # every table 12 rows long, each cell 300 characters
                db.set_copy(key, copy.dump_rows([[make(min(slot.max_chars, LONG))] * 2] * min(slot.max_rows, ITEMS)), None)
            elif key.startswith(("vodic.", "karton.") + NEW_PREFIXES + GYM_PREFIXES):   # the guide's, the karton's,
                # the gym training's (26.11.2026) and every
                # member page's texts (25.11.2026) 300 characters in three lines (span.t: the breaks show)
                db.set_copy(key, "\n".join([make(LONG // 3)] * 3), None)
            elif key in copy.BASE_OF or key in copy.BASE_OF.values():   # a price and its base (23.11.2026) hold
                db.set_copy(key, "1 € " + make(min(slot.max, LONG) - 4), None)   # a number, so the base line prints,
                                                        # and their sign, so the page adds none
            else:                                       # every text 300 characters
                db.set_copy(key, make(min(slot.max, LONG)), None)
        for a in db.announcements(all=True):            # and every text of every announcement; they stay
            for column in copy.ANNOUNCEMENT_BLANK:      # on (both show), the photo below
                db.set_announcement_field(a.id, column, make(LONG), None)
        for g in db.gym_cards(all=True):                # every text of every gym card, its bullets 12 of 60,
            for column in copy.GYM_CARD_COLUMNS.values():   # its extra lines 12 of 300
                db.set_gym_card_field(g.id, column, make(LONG), None)
            db.set_gym_card_list(g.id, "points", [make(ITEM)] * ITEMS, None)
            db.set_gym_card_list(g.id, "extra", [make(LONG)] * ITEMS, None)
        # and an empty optional text here and there, which stays empty since
        # 20.10.2026 and takes its box along, on the landing alone: the word
        # before Individualno's first other price, the second
        # announcement's chip and link, the second gym card's lead (its
        # <p class="lead"> stays). Not a unit: /moja-clanarina prints
        # those too, and nothing pins its "Dodaj plan" cards' prices, which
        # stay level (measured at their bottom edge) only while each card's
        # name, description and price are as long as its neighbours', as
        # an empty unit beside 300-character ones is not; emptied() walks
        # "/ terapija" with the default texts instead.
        db.set_copy("price.poluindividualni.word", "", None)
        for column in ("tag", "cta"):
            db.set_announcement_field(two, column, "", None)
        db.set_gym_card_field(individualno, "lead", "", None)
        photo_on()

    def photo_on():
        """The first announcement over a photo, the second plain: every walk
        measures a photo card beside a plain one, or among them in a phone's
        row. Written where the server thread will look for it, this test's
        own MEDIA_DIR (the autouse fixture)."""
        config.MEDIA_DIR.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (1600, 900), (70, 92, 112)).save(config.MEDIA_DIR / PHOTO_NAME, "JPEG", quality=82)
        db.set_announcement_image(one, PHOTO_NAME)

    def photo_edit(pg):
        """The editor's photo pills in a browser (base.html), on the first
        card in edit mode. "Promijeni sliku" opens the file picker; the
        chosen file goes up, and the card shows the new photo at once (first
        in the card, .has-img, data-photo) with its pills, the photo it
        replaced deleted. "Ukloni sliku" asks first ("Ukloni?"), and its
        second tap leaves the card plain, row and file gone. "Dodaj sliku"
        then puts a photo on the plain card. The walks' photo is put back,
        the page reloaded, for what follows."""
        out, card = [], pg.locator(f"#aktualno {CARD}")

        def send(before):
            """A file picked with the card's .ed-img: the problems seen, and the stored name."""
            with pg.expect_file_chooser() as chooser:
                card.locator(".ed-img").click()
            chooser.value.set_files({"name": "nova.jpg", "mimeType": "image/jpeg", "buffer": picture(1200, 800)})
            try:
                pg.wait_for_function("""([card, before]) => { const i = document.querySelector(card).firstElementChild;
                  return i.matches('img.bg') && i.getAttribute('src') !== before && i.complete && i.naturalWidth > 0; }""",
                                     arg=[CARD, before], timeout=10000)
            except PlaywrightTimeout:
                return ["a photo sent from the editor did not show first in its card"], ""
            name = db.announcement(one).image or ""
            seen = pg.evaluate("""(card) => { const c = document.querySelector(card);
              return [c.classList.contains('has-img'), c.hasAttribute('data-photo'), c.firstElementChild.getAttribute('src'),
                      [...c.querySelectorAll('.ed-img, .ed-img-x')].map(b => b.textContent), document.getElementById('copyBar').hidden]; }""", CARD)
            if seen != [True, True, f"/slika/{name}", ["Promijeni sliku", "Ukloni sliku"], True] or not name.startswith(f"aktualno-{one}-"):
                return [f"after an upload the card is {seen}, the row {name!r}"], name
            return [], name

        pg.click("#copyToggle")
        problems, name = send(f"/slika/{PHOTO_NAME}")                  # Promijeni sliku
        out += problems
        if (config.MEDIA_DIR / PHOTO_NAME).exists():
            out.append("the photo an upload replaced is still stored")
        x = card.locator(".ed-img-x")
        x.click()
        if x.text_content() != "Ukloni?" or db.announcement(one).image != name:
            out.append(f"one tap on Ukloni sliku: {x.text_content()!r}, the row {db.announcement(one).image!r}")
        x.click()
        try:
            pg.wait_for_function("""(card) => { const c = document.querySelector(card);
              return !c.classList.contains('has-img') && !c.hasAttribute('data-photo') && !c.querySelector('img.bg, .ed-img-x')
                     && c.querySelector('.ed-img').textContent === 'Dodaj sliku'; }""", arg=CARD, timeout=10000)
        except PlaywrightTimeout:
            out.append("the second tap on Ukloni sliku did not leave the card plain")
        if db.announcement(one).image is not None or (config.MEDIA_DIR / name).exists():
            out.append("after Ukloni sliku its name or its file is still there")
        problems, name = send(None)                                    # Dodaj sliku, on the plain card
        out += [f"onto a plain card: {p}" for p in problems]
        pg.click("#copyToggle")                                        # Gotovo (the reload ends edit mode too)
        photo_on(); pg.reload(); pg.wait_for_load_state("networkidle")
        return out

    def flip(pg):
        """The editor's switch in a browser: in edit mode the first
        announcement, switched off, stays on the page with its content dimmed
        (not its toggle), and both cards show one under the other, each the
        row's width: a grid, not a scroller, so the editor reaches the one
        that is off (it has no dot), and no dots under them; the row's
        negative margins widen neither the page nor the hero. After a reload it
        is gone and the second is alone (.single on their box), as wide as the
        row's content, with no dots. The same at every width. Switched back on
        for the walks after this one."""
        out = []
        pg.click("#copyToggle"); pg.locator("#aktualno .ed-flag").first.click()
        pg.wait_for_function("""() => { const b = document.querySelector('#aktualno .ed-flag');
          return b.getAttribute('aria-pressed') === 'false' && b.closest('.event').classList.contains('is-off'); }""", timeout=5000)
        seen = pg.evaluate("""() => { const c = document.querySelector('#aktualno .event'), o = el => +getComputedStyle(el).opacity;
          return [c.getBoundingClientRect().height > 0, o(c.querySelector('.head')), o(c.querySelector('.ed-flag')),
                  o(c.querySelector('.ed-ann-x > button'))]; }""")
        if seen != [True, 0.55, 1, 0.55]:
            out.append(f"a strip switched off in edit mode (shown, its title block's, its toggle's and its Obriši najavu's "
                       f"opacity): {seen}")
        stacked = pg.evaluate("""() => { const row = document.querySelector('#aktualno'), cs = getComputedStyle(row);
          const [a, b] = [...row.querySelectorAll('.event')].map(c => c.getBoundingClientRect());
          const de = document.documentElement, hero = row.parentElement;
          return {grid: cs.display, scrolls: row.scrollWidth !== row.clientWidth, dots: getComputedStyle(row.nextElementSibling).display,
                  room: row.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight), widths: [a.width, b.width],
                  under: b.top >= a.bottom - 1, lefts: [a.left, b.left],
                  overflow: [de.scrollWidth - de.clientWidth, hero.scrollWidth - hero.clientWidth]}; }""")
        if (stacked["grid"] != "grid" or stacked["scrolls"] or stacked["dots"] != "none" or not stacked["under"]
                or abs(stacked["lefts"][0] - stacked["lefts"][1]) > 1 or any(abs(x - stacked["room"]) > 1 for x in stacked["widths"])
                or stacked["overflow"] != [0, 0]):
            out.append(f"in edit mode, one announcement off, they are not one under the other, each the row's width, without dots "
                       f"and without overflow (the page's, the hero's): {stacked}")
        pg.click("#copyToggle")                                        # Gotovo, then the visitor's view
        pg.reload(); pg.wait_for_load_state("networkidle")
        cards = pg.locator("#aktualno .event")
        if cards.nth(0).is_visible() or not cards.nth(1).is_visible():
            out.append("after a reload the card switched off shows, or the other one does not")
        alone = pg.evaluate("""() => { const row = document.querySelector('#aktualno'), cs = getComputedStyle(row), [a, b] = row.querySelectorAll('.event');
          return {single: row.classList.contains('single'), off: getComputedStyle(a).display, width: b.getBoundingClientRect().width,
                  room: row.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight),
                  dots: document.querySelectorAll('#aktualno + .dots button').length, hidden: row.nextElementSibling.hidden}; }""")
        if not alone["single"] or alone["off"] != "none":
            out.append(f"after a reload their box is not .single, or the card switched off is not display: none: {alone}")
        if abs(alone["width"] - alone["room"]) > 1:
            out.append(f"the one announcement left is {alone['width']}px of the row's {alone['room']}px")
        if alone["dots"] or not alone["hidden"]:
            out.append(f"one announcement left, and {alone['dots']} dots under it (their box hidden: {alone['hidden']})")
        if db.announcement(one).shown:
            out.append("the switch was not stored")
        out += pg.evaluate(MEASURE, True)["problems"]
        db.set_announcement_shown(one, True)
        return out

    def add_drop(pg):
        """The editor's "+ Dodaj najavu" and "Obriši najavu" in a browser.
        In edit mode the first adds a card: the page comes back on
        #aktualno with three, the new one last with its placeholders, and
        three dots under them (outside edit mode again). In edit mode the
        three stack, nothing overflowing, and the new card's "Obriši najavu"
        asks first ("Obriši?" at one tap, the card still there); its second
        tap deletes it, and the page comes back with the two cards of the
        walks. Both forms bring the page back in edit mode (the one-shot
        flag they leave, base.html: edit mode outlives no other load)."""
        out = []
        pg.click("#copyToggle")
        with pg.expect_navigation():
            pg.click(".ed-add-ann button")
        pg.wait_for_load_state("networkidle")
        cards = db.announcements(all=True)
        if [a.id for a in cards[:2]] != [one, two] or len(cards) != 3 or cards[2].title != copy.ANNOUNCEMENT_BLANK["title"]:
            out.append(f"+ Dodaj najavu left the cards {[(a.id, a.title[:12]) for a in cards]}")
        seen = pg.evaluate("""() => [document.querySelectorAll('#aktualno .event').length,
                                     document.querySelectorAll('#aktualno + .dots button').length,
                                     document.querySelector('#aktualno .event:last-child h2').textContent, location.hash]""")
        if seen != [3, 3, copy.ANNOUNCEMENT_BLANK["title"], "#aktualno"]:
            out.append(f"after + Dodaj najavu (cards, dots, the last one's title, the address' #): {seen}")
        if not pg.evaluate("document.body.classList.contains('editing')"):   # back in edit mode: the one-shot flag
            out.append("after + Dodaj najavu the page is not in edit mode any more")
        out += pg.evaluate(EDIT_ROW)
        x = pg.locator("#aktualno .event").nth(2).locator(".ed-ann-x > button")
        x.click()
        if x.text_content() != "Obriši?" or len(db.announcements(all=True)) != 3:
            out.append(f"one tap on Obriši najavu: {x.text_content()!r}, {len(db.announcements(all=True))} cards")
        with pg.expect_navigation():
            x.click()
        pg.wait_for_load_state("networkidle")
        left, shown = [a.id for a in db.announcements(all=True)], pg.locator("#aktualno .event").count()
        if left != [one, two] or shown != 2:
            out.append(f"the second tap on Obriši najavu left the cards {left}, {shown} on the page")
        if not pg.evaluate("document.body.classList.contains('editing')"):   # drop() leaves the flag too
            out.append("after Obriši najavu the page is not in edit mode any more")
        pg.click("#copyToggle")                                        # Gotovo
        return out

    def gym_rows():
        """The gym's cards as rows in a browser, the editor's way, with the
        default texts. At 1280px the two cards are two columns. In edit mode
        "+ Dodaj karticu" adds a third: the page comes back on #dvorana,
        still in edit mode, the new card last with its placeholders and no
        plan; out of edit mode the three are three columns, as wide as the
        tiers' row, the prices level, the new card's own "na upit" its price
        and "Javi nam se →" its button. At 390px they are the swipe row, a
        card 92% wide and a sliver of the next; in edit mode they stack,
        without dots, and the third switched off stays, dimmed but for its
        switch. Reloaded out of edit mode it is gone, and at 1280px the row
        is two columns again, for the editor and for a guest. Its "Obriši
        karticu" asks first ("Obriši?", the card still there); the second
        tap deletes it: the two cards the walks after this one expect, the
        page back in edit mode (the one-shot flag, as after + Dodaj
        karticu). No page errors on the way."""
        out, errs = [], []

        def opened(w, email):
            pg = context(w, email).new_page(); pg.on("pageerror", lambda e: errs.append(f"{w}px: {e}"))
            pg.goto(server + "/#dvorana"); pg.wait_for_load_state("networkidle"); pg.evaluate("document.fonts.ready")
            return pg

        wide = opened(1280, "trener@test.local")
        out += [f"1280px, two cards: {p}" for p in wide.evaluate(GYM, 2)]
        wide.click("#copyToggle")
        with wide.expect_navigation():
            wide.click(".ed-add-gym button")
        wide.wait_for_load_state("networkidle")
        cards = db.gym_cards(all=True)
        third = cards[-1].id
        if len(cards) != 3 or cards[2].plan_keys or cards[2].title != copy.GYM_CARD_BLANK["title"]:
            out.append(f"+ Dodaj karticu left the cards {[(g.id, g.title[:12], g.plans) for g in cards]}")
        seen = wide.evaluate("""() => [document.body.classList.contains('editing'), location.hash,
                                       document.querySelectorAll('#dvorana .gym-grid > .offer').length]""")
        if seen != [True, "#dvorana", 3]:
            out.append(f"after + Dodaj karticu (edit mode, the address' #, the cards): {seen}")
        wide.click("#copyToggle")                                      # Gotovo: the visitor's view
        out += [f"1280px, three cards: {p}" for p in wide.evaluate(GYM, 3)]
        new = f'[data-flag="dvorana.{third}.show"]'
        seen = wide.evaluate("""(card) => { const c = document.querySelector(card);
          return [[...c.querySelectorAll('.price')].filter(p => getComputedStyle(p).display !== 'none').map(p => p.textContent.trim()).join(),
                  c.querySelector('.foot a').textContent.trim()]; }""", new)
        if seen != ["na upit", "Javi nam se →"]:
            out.append(f"the new card's price and button: {seen}")

        phone = opened(390, "trener@test.local")
        out += [f"390px, three cards: {p}" for p in phone.evaluate(GYM, 3)]
        phone.click("#copyToggle")
        out += [f"390px edit mode: {p}" for p in phone.evaluate(GYM_EDIT)]
        phone.locator(f"{new} .ed-flag").click()
        try:
            phone.wait_for_function("(card) => document.querySelector(card).classList.contains('is-off')", arg=new, timeout=5000)
        except PlaywrightTimeout:
            out.append("the new card's switch did not switch it off")
        seen = phone.evaluate("""(card) => { const c = document.querySelector(card), o = el => +getComputedStyle(el).opacity;
          return [c.getBoundingClientRect().height > 0, o(c.querySelector('h3')), o(c.querySelector('.ed-flag')),
                  o(c.querySelector('.ed-gym-x > button'))]; }""", new)
        if seen != [True, 0.55, 1, 0.55]:
            out.append(f"a gym card switched off in edit mode (shown, its title's, its switch's and its Obriši karticu's opacity): {seen}")
        out += [f"390px edit mode, one off: {p}" for p in phone.evaluate(GYM_EDIT)]
        if db.gym_card(third).shown:
            out.append("the switch was not stored")
        phone.click("#copyToggle"); phone.reload(); phone.wait_for_load_state("networkidle")   # out of edit mode
        out += [f"390px, one off: {p}" for p in phone.evaluate(GYM, 2)]
        wide.reload(); wide.wait_for_load_state("networkidle")
        out += [f"1280px, one off: {p}" for p in wide.evaluate(GYM, 2)]
        guest = opened(1280, None)
        out += [f"1280px guest, one off: {p}" for p in guest.evaluate(GYM, 2)]

        wide.click("#copyToggle")                                      # Obriši karticu: two taps
        x = wide.locator(f"{new} .ed-gym-x > button")
        x.click()
        if x.text_content() != "Obriši?" or db.gym_card(third) is None:
            out.append(f"one tap on Obriši karticu: {x.text_content()!r}, the card {'there' if db.gym_card(third) else 'gone'}")
        with wide.expect_navigation():
            x.click()
        wide.wait_for_load_state("networkidle")
        left, shown = [g.id for g in db.gym_cards(all=True)], wide.locator("#dvorana .gym-grid > .offer").count()
        if len(left) != 2 or third in left or shown != 2:
            out.append(f"the second tap on Obriši karticu left the cards {left}, {shown} on the page")
        if not wide.evaluate("document.body.classList.contains('editing')"):
            out.append("after Obriši karticu the page is not in edit mode any more")
        wide.click("#copyToggle")                                      # Gotovo
        for pg in (wide, phone, guest):
            pg.context.close()
        return [f"[gym rows] {p}" for p in out + [f"js: {e}" for e in errs]]

    def hours_rows():
        """The opening hours as rows in a browser, the editor's way, with the
        default rows, at 390px on a touch screen and at 1280px. In edit mode
        every row carries its ✕ and the table its "+ Dodaj red". The ✕ on
        the second row asks first ("Ukloni?", the row still stored); its
        second tap removes it, and the table is redrawn with two rows,
        renumbered (the cells' indexes and bar labels, the ✕s' names), as
        stored. "+ Dodaj red" adds a third, "dan" / "sati". A cell emptied
        and saved stays, empty (the bar says so before Spremi), its row
        kept, and a visitor's table has that empty cell. Nothing of the
        table leaves its card (EDIT_HOURS); no page errors. The default rows
        are put back for the walks after this one."""
        out, errs, slot = [], [], copy.SLOTS[HOURS]
        d = [list(row) for row in slot.default]
        stored = lambda: copy.load_rows(db.copy_texts().get(HOURS), slot)
        cells = """() => [...document.querySelectorAll('#kontakt table[data-rows] tr')].map(tr =>
          [...tr.querySelectorAll('.ed')].map(s => [s.dataset.index, s.dataset.part, s.dataset.label, s.textContent])
          .concat([tr.querySelector('.ed-x').getAttribute('aria-label')]))"""
        rows = "(n) => document.querySelectorAll('#kontakt table[data-rows] tr').length === n"
        for w in (390, 1280):
            ctx = context(w, "trener@test.local")
            pg = ctx.new_page(); pg.on("pageerror", lambda e, w=w: errs.append(f"{w}px: {e}"))
            pg.goto(server + "/#kontakt"); pg.wait_for_load_state("networkidle"); pg.evaluate("document.fonts.ready")
            pg.click("#copyToggle")
            table = pg.locator("#kontakt table[data-rows]")
            add = pg.locator("#kontakt table[data-rows] + .ed-add")
            seen = [table.locator("tr").count(), table.locator(".ed-x:visible").count(), add.is_visible()]
            if seen != [3, 3, True]:
                out.append(f"{w}px: in edit mode (rows, ✕ shown, + Dodaj red shown): {seen}")
            out += [f"{w}px edit mode: {p}" for p in pg.evaluate(EDIT_HOURS)]

            x = table.locator("tr").nth(1).locator(".ed-x")              # ✕ on the second row: two taps
            x.click()
            if x.text_content() != "Ukloni?" or stored() != d:
                out.append(f"{w}px: one tap on a row's ✕: {x.text_content()!r}, stored {stored()}")
            x.click()
            try:
                pg.wait_for_function(rows, arg=2, timeout=5000)
            except PlaywrightTimeout:
                out.append(f"{w}px: the second tap on the ✕ did not leave two rows")
            want = [[["0", "0", "Radno vrijeme, red 1: dani", d[0][0]], ["0", "1", "Radno vrijeme, red 1: sati", d[0][1]], "Ukloni red 1"],
                    [["1", "0", "Radno vrijeme, red 2: dani", d[2][0]], ["1", "1", "Radno vrijeme, red 2: sati", d[2][1]], "Ukloni red 2"]]
            if pg.evaluate(cells) != want or stored() != [d[0], d[2]]:
                out.append(f"{w}px: after the ✕ the table is {pg.evaluate(cells)}, stored {stored()}")

            add.click()                                                   # + Dodaj red
            try:
                pg.wait_for_function(rows, arg=3, timeout=5000)
            except PlaywrightTimeout:
                out.append(f"{w}px: + Dodaj red added no row")
            last = pg.evaluate(cells)[-1]
            if [c[3] for c in last[:2]] != ["dan", "sati"] or last[2] != "Ukloni red 3" or stored() != [d[0], d[2], ["dan", "sati"]]:
                out.append(f"{w}px: + Dodaj red left {last}, stored {stored()}")

            hours_cell = table.locator("tr").nth(0).locator('[data-part="1"]')   # the first row's hours, emptied
            hours_cell.click()
            hours_cell.fill("")
            bar = [pg.locator(f"#copyBar {s}").text_content() for s in (".cb-label", ".cb-msg")] + [pg.locator("#cbReset").text_content()]
            if bar != ["Radno vrijeme, red 1: sati", "Prazno: Spremi ostavlja polje prazno.", "Zadano (cijela tablica)"]:
                out.append(f"{w}px: the bar over an emptied cell says {bar}")
            pg.click("#cbSave")
            try:
                pg.wait_for_function("""() => { const s = document.querySelector('#kontakt table[data-rows] [data-index="0"][data-part="1"]');
                  return s && s.textContent === '' && document.getElementById('copyBar').hidden; }""", timeout=5000)
            except PlaywrightTimeout:
                out.append(f"{w}px: the emptied cell did not save as an empty cell")
            if stored() != [[d[0][0], ""], d[2], ["dan", "sati"]] or pg.evaluate(cells)[0][1][3] != "":
                out.append(f"{w}px: after emptying a cell the table is {pg.evaluate(cells)}, stored {stored()}")
            out += [f"{w}px edit mode, changed: {p}" for p in pg.evaluate(EDIT_HOURS)]
            pg.click("#copyToggle")                                       # Gotovo: the ✕s' column goes
            if pg.evaluate("[...document.querySelectorAll('#kontakt td.ed-xc')].some(td => getComputedStyle(td).display !== 'none')"):
                out.append(f"{w}px: out of edit mode the ✕s' column still shows")
            visitor = TestClient(app).get("/").text.split('id="kontakt"')[1].split("</table>")[0]
            if f'<tr><td class="d"><span class="t">{d[0][0]}</span></td><td></td></tr>' not in visitor or visitor.count("<tr>") != 3:
                out.append(f"{w}px: a visitor's table is not the edited one with its empty cell")
            db.reset_copy(HOURS)
            ctx.close()
        return [f"[hours rows] {p}" for p in out + [f"js: {e}" for e in errs]]

    def emptied():
        """An emptied text in a browser, the editor's way (20.10.2026: it
        stays empty, a number gets its default back), with the default
        texts, at 390px on a touch screen and at 1280px. In edit mode the
        trainer opens Individualno's "/ terapija" (rehabilitacija's unit)
        and empties it: the bar says "Prazno: Spremi ostavlja prazno." (on
        a wide screen "… · Zadano vraća izvorni tekst.", where there is
        room), and Spremi stores it empty; its box stays, empty and still
        clickable (it has a size, and a click opens it again). Its amount,
        a number, emptied says "Prazno: Spremi vraća izvorni tekst." (then
        Odustani). The second announcement's emptied link keeps a box in
        edit mode too. Out of edit mode and reloaded, his line reads "… od
        30 €" with nothing after it, the € its last ink, and that link is
        gone, as on a guest's page; nothing overflows. Zadano brings
        "/ terapija" back, its row gone. No page errors."""
        out, errs, key = [], [], "price.rehabilitacija.unit"
        unit = f'#dvorana .price-note:not(.room) [data-copy="{key}"]'
        amount = '#dvorana .price-note:not(.room) [data-copy="price.rehabilitacija.amount"]'
        cta = f'[data-copy="aktualno.{two}.cta"]'
        line = r"""() => { const p = [...document.querySelectorAll('#dvorana .price-note')].find(n => !n.classList.contains('room'));
          const whole = [...p.querySelectorAll('.whole')].pop(), tw = document.createTreeWalker(whole, NodeFilter.SHOW_TEXT);
          let euro = null; for (let n = tw.nextNode(); n; n = tw.nextNode()) if (n.textContent.includes('€')) euro = n;
          const r = document.createRange(); r.selectNodeContents(euro);
          const foot = document.querySelectorAll('#aktualno .event')[1].querySelector('.foot');
          return [p.innerText.replace(/\s+/g, ' ').trim(), Math.round(whole.getBoundingClientRect().right - r.getBoundingClientRect().right),
                  !!foot && getComputedStyle(foot).display !== 'none']; }"""
        db.set_announcement_field(two, "cta", "", None)
        for w in (390, 1280):
            phone = w < 600
            ctx = context(w, "trener@test.local")
            pg = ctx.new_page(); pg.on("pageerror", lambda e, w=w: errs.append(f"{w}px: {e}"))
            pg.goto(server + "/#dvorana"); pg.wait_for_load_state("networkidle"); pg.evaluate("document.fonts.ready")
            pg.click("#copyToggle")
            box = pg.locator(unit)
            box.click(); box.fill("")
            bar = [pg.locator("#copyBar .cb-label").inner_text(), pg.locator("#copyBar .cb-msg").inner_text()]
            said = "Prazno: Spremi ostavlja prazno." if phone else "Prazno: Spremi ostavlja prazno · Zadano vraća izvorni tekst."
            if bar != ["Cijena · kineziterapija: jedinica", said]:
                out.append(f"{w}px: the bar over the emptied unit says {bar}")
            pg.click("#cbSave")
            try:
                pg.wait_for_function(f"""() => document.querySelector('{unit}').textContent === ''
                  && document.getElementById('copyBar').hidden""", timeout=5000)
            except PlaywrightTimeout:
                out.append(f"{w}px: the emptied unit did not save empty")
            if db.copy_texts().get(key) != "":
                out.append(f"{w}px: stored {db.copy_texts().get(key)!r} for the emptied unit")
            size = box.bounding_box()
            if not size or size["width"] < 20 or size["height"] < 8:
                out.append(f"{w}px: the emptied unit's box in edit mode is {size}")
            box.click()                                               # still clickable: it opens again
            if pg.locator("#copyBar").is_hidden() or pg.locator("#copyBar .cb-label").inner_text() != "Cijena · kineziterapija: jedinica":
                out.append(f"{w}px: a click on the emptied unit's box does not open it")
            pg.click("#cbCancel")
            number = pg.locator(amount)                               # a number: Spremi would bring its default back
            number.click(); number.fill("")
            if pg.locator("#copyBar .cb-msg").inner_text() != "Prazno: Spremi vraća izvorni tekst.":
                out.append(f"{w}px: the bar over the emptied amount says {pg.locator('#copyBar .cb-msg').inner_text()!r}")
            pg.click("#cbCancel")
            if number.text_content() != "50":
                out.append(f"{w}px: Odustani left the amount {number.text_content()!r}")
            link = pg.locator(cta).bounding_box()                    # the emptied link keeps a box in edit mode
            if not link or link["width"] < 20 or link["height"] < 8:
                out.append(f"{w}px: the emptied link's box in edit mode is {link}")
            pg.click("#copyToggle"); pg.reload(); pg.wait_for_load_state("networkidle")   # Gotovo, reloaded
            guest = context(w).new_page()
            guest.goto(server + "/#dvorana"); guest.wait_for_load_state("networkidle"); guest.evaluate("document.fonts.ready")
            for who, page in (("the trainer", pg), ("a guest", guest)):
                seen = page.evaluate(line)
                if seen != ["u dvoje ili troje 25 € / trening (Bazna cijena na 10.9.2026.: 25 €) · kineziterapija 50 € (Bazna cijena na 10.9.2026.: 50 €)",
                            0, False]:                                 # (each price's base in brackets, 23.11.2026)
                    out.append(f"{w}px: {who} out of edit mode sees (the line, px after its €, the emptied link) {seen}")
                out += [f"{w}px {who}: {p}" for p in page.evaluate(MEASURE, True)["problems"]]
            pg.click("#copyToggle")                                    # Zadano brings it back
            box.click(); pg.click("#cbReset")
            try:
                pg.wait_for_function(f"""() => document.querySelector('{unit}').textContent === '/ terapija'
                  && document.getElementById('copyBar').hidden""", timeout=5000)
            except PlaywrightTimeout:
                out.append(f"{w}px: Zadano did not bring '/ terapija' back")
            if key in db.copy_texts():
                out.append(f"{w}px: after Zadano the unit still has a row")
            pg.click("#copyToggle")
            ctx.close(); guest.context.close()
        db.set_announcement_field(two, "cta", copy.ANNOUNCEMENT_EXAMPLES[1]["cta"], None)
        return [f"[emptied] {p}" for p in out + [f"js: {e}" for e in errs]]

    def extra_lines():
        """The extra lines in a browser, the editor's way (20.10.2026), with
        the default texts, at 1280px and at 390px on a touch screen. With
        none yet the trainer's page out of edit mode has no box for them,
        no empty list's and no "+ Dodaj tekst", and a guest's distance from
        the headline to the announcements. In edit mode "+ Dodaj tekst" (a
        32px pill) under PRO's bullets opens a new line, the bar naming it
        ("Online 2: dodatni tekst 1"): typed and saved (Spremi), it is
        stored; the hero's adds one the same way. Out of edit mode
        (reloaded), and for a guest, both are in their places (PLACED: the
        hero's between the headline and the announcements, PRO's under its
        bullets, every tier's price under its lines, from 900px the three
        level), and nothing overflows (MEASURE, LANDING). A line's ✕ asks first
        ("Ukloni?", the line still stored); its second tap removes it, the
        list is stored empty and takes no room, and "+ Dodaj tekst" stays.
        No page errors, nothing in the console. Both lists are emptied
        again for the walks after this one."""
        out, errs, pro, hero = [], [], "offer.online2.extra", "hero.extra"
        said = {pro: "Uz PRO: tjedna provjera napretka s trenerom.", hero: "Novi termini od studenog — javi se na vrijeme."}
        stored = lambda key: copy.load_items(db.copy_texts().get(key), copy.SLOTS[key])
        none = """() => [[...document.querySelectorAll('ul.lines, ul.lines + .ed-add')].filter(e => e.getClientRects().length).length,
          document.querySelectorAll('ul.lines').length,
          document.querySelector('#aktualno .event').getBoundingClientRect().top - document.querySelector('.hero h1').getBoundingClientRect().bottom]"""
        for w in (1280, 390):

            def opened(email, w=w):
                pg = context(w, email).new_page()
                pg.on("pageerror", lambda e: errs.append(f"{w}px: {e}"))
                pg.on("console", lambda m: m.type == "error" and errs.append(f"{w}px console: {m.text}"))
                pg.goto(server + "/"); pg.evaluate("document.fonts.ready")
                return pg

            pg, guest = opened("trener@test.local"), opened(None)
            mine, theirs = pg.evaluate(none), guest.evaluate(none)
            if mine[:2] != [0, 8] or abs(mine[2] - theirs[2]) > .5:
                out.append(f"{w}px: with no line the editor's page (boxes shown, lists, headline to announcement) "
                           f"is {mine}, a guest's {theirs}")
            pg.click("#copyToggle")
            for key in (pro, hero):                                    # + Dodaj tekst, typed, Spremi
                add = pg.locator(f'ul[data-list="{key}"] + .ed-add')
                size = add.bounding_box()
                if not add.is_visible() or not size or size["height"] < 32 or add.text_content() != "+ Dodaj tekst":
                    out.append(f"{w}px: {key}'s + Dodaj tekst in edit mode: {size}, {add.text_content()!r}")
                    continue
                add.click()
                pg.keyboard.type(said[key])
                if pg.locator("#copyBar .cb-label").inner_text() != copy.SLOTS[key].label + " 1":
                    out.append(f"{w}px: the bar over {key}'s new line says {pg.locator('#copyBar .cb-label').inner_text()!r}")
                pg.click("#cbSave")
                try:
                    pg.wait_for_function("""([key, text]) => { const s = document.querySelector(`ul[data-list="${key}"] .ed`);
                      return !!s && s.textContent === text && !s.hasAttribute('data-fresh') && document.getElementById('copyBar').hidden; }""",
                                         arg=[key, said[key]], timeout=5000)
                except PlaywrightTimeout:
                    out.append(f"{w}px: {key}'s new line did not save")
                if stored(key) != [said[key]]:
                    out.append(f"{w}px: {key} stored {stored(key)}")
            pg.click("#copyToggle")                                    # Gotovo, reloaded: his page is a visitor's
            for page in (pg, guest):                                   # (a reload: edit mode's stacked rows leave
                page.reload(); page.wait_for_load_state("networkidle"); page.evaluate("document.fonts.ready")   # a dot lit)
            for who, page in (("the trainer", pg), ("a guest", guest)):
                out += [f"{w}px {who}: {p}" for p in page.evaluate(PLACED, [w, said[pro], said[hero]])]
                out += [f"{w}px {who}: {p}" for p in page.evaluate(MEASURE, True)["problems"]]
                out += [f"{w}px {who}: {p}" for p in page.evaluate(LANDING, [w, True])]
            pg.click("#copyToggle")                                    # a line's ✕: two taps
            x = pg.locator(f'ul[data-list="{pro}"] .ed-x')
            x.click()
            if x.text_content() != "Ukloni?" or stored(pro) != [said[pro]]:
                out.append(f"{w}px: one tap on a line's ✕: {x.text_content()!r}, stored {stored(pro)}")
            x.click()
            try:
                pg.wait_for_function("(key) => !document.querySelector(`ul[data-list=\"${key}\"] li`)", arg=pro, timeout=5000)
            except PlaywrightTimeout:
                out.append(f"{w}px: the second tap on a line's ✕ did not remove it")
            seen = pg.evaluate("""(key) => { const ul = document.querySelector(`ul[data-list="${key}"]`), add = ul.nextElementSibling;
              return [ul.getClientRects().length, add.getClientRects().length > 0]; }""", pro)
            if stored(pro) != [] or seen != [0, True]:
                out.append(f"{w}px: after the ✕ the list is stored {stored(pro)}, (its boxes, + Dodaj tekst shown) {seen}")
            pg.click("#copyToggle")
            db.reset_copy(pro); db.reset_copy(hero)
            pg.context.close(); guest.context.close()
        return [f"[extra lines] {p}" for p in out + [f"js: {e}" for e in errs]]

    def cjenik(make, strict=True):
        """Cjenik in a browser, with the texts fill() left and eight services
        of the gym owner's own, each text 300 characters of `make`: the
        trainer's, out of edit mode and in it, and ivan's (grupni his), at
        360, 390, 900 and 1280px. Nothing overflows, widens the page or is
        cut (MEASURE), no part of a card is over another or outside it, and
        no row has a hole (CARDS). No page error, nothing in the console."""
        out, errs = [], []
        for items in db.price_items().values():
            for item in items:
                db.delete_price_item(item.id)
        for section, *_ in copy.PRICE_ITEM_EXAMPLES:
            db.add_price_item(section, None, {"name": make(LONG), "note": make(LONG), "price": "1 € " + make(LONG - 4),
                                              "unit": make(LONG), "base_price": "1 € " + make(LONG - 4), "base_label": make(LONG)})
        for email, modes in (("trener@test.local", (False, True)), ("ivan@test.local", (False,))):
            for w in (360, 390, 900, 1280):
                pg = context(w, email).new_page()
                pg.on("pageerror", lambda e, w=w: errs.append(f"{w}px: {e}"))
                pg.on("console", lambda m, w=w: m.type == "error" and errs.append(f"{w}px console: {m.text}"))
                pg.goto(server + "/cjenik"); pg.evaluate("document.fonts.ready")
                for editing in modes:
                    where = f"{email} {w}px{' edit mode' if editing else ''}"
                    if editing:
                        pg.click("#copyToggle")
                    out += [f"{where}: {p}" for p in pg.evaluate(MEASURE, strict)["problems"]]
                    out += [f"{where}: {p}" for p in pg.evaluate(CARDS, len(copy.PRICE_ITEM_EXAMPLES))]
                pg.context.close()
        return [f"[cjenik] {p}" for p in out + [f"js: {e}" for e in errs]]

    def karton(widths, strict=True):
        """The karton's three views with the long texts (fill(): every karton
        text 300 characters in three lines, or one word of 300), on the
        karton_rows() the test began with: ivan's own (a member's: every
        kind of row), the trainer's own (a staff member's), out of edit mode
        and in it (the panel "Svi tekstovi kartona" under the diary, every
        text there), and his view of ivan's (25.11.2026). On each, every
        form opened (its .editing, as its button does), and every <details>
        open.
        Nothing overflows, widens the page or is cut (MEASURE); no page
        errors."""
        out, errs = [], []
        OPEN = """() => { for (const f of document.querySelectorAll('main .le-edit')) f.closest('[id]').classList.add('editing');
          for (const d of document.querySelectorAll('main details')) d.open = true;
          if (document.activeElement) document.activeElement.blur(); }"""
        for w in widths:
            for email, paths in (("ivan@test.local", ("/karton",)), ("trener@test.local", ("/karton", f"/karton/{ivan}"))):
                pg = context(w, email, ready=True).new_page()
                pg.on("pageerror", lambda e, w=w: errs.append(f"{w}px: {e}"))
                for path in paths:
                    pg.goto(server + path); pg.evaluate("document.fonts.ready")
                    pg.evaluate(OPEN)
                    where = f"[karton {email} {w}px {path}]"
                    out += [f"{where} {p}" for p in pg.evaluate(MEASURE, strict)["problems"]]
                    if email.startswith("trener") and path == "/karton":           # his own, in edit mode: the panel
                        toggle = "() => document.getElementById('copyToggle').click()"   # (a page that overflowed
                        pg.evaluate(toggle)                                          # would hide the pill: say why)
                        if not pg.is_visible(".k-texts"):
                            out.append(f"{where} edit mode: no panel")
                        out += [f"{where} edit mode: {p}" for p in pg.evaluate(MEASURE, strict)["problems"]]
                        pg.evaluate(toggle)
                pg.context.close()
        return out + [f"[karton] js: {e}" for e in errs]

    def members(widths, strict=True):
        """The member pages with the long texts (25.11.2026: every text of
        them a slot, fill() gives each 300 characters in three lines, or one
        word): a guest's login pages, the reset and the sent-link pages, and
        the login window (both its tabs); ana's (grupni, individualni and
        online) osvrt prompt after her login, her raspored (the week, on a
        phone the day of her termini with the sheet open on one, the month,
        the series' report, a ✕'s confirm dialog), the install banner (on a
        phone: never on a desktop), the online list, the programme, the day
        (each exercise open, as a tap opens it), the player (a step with its
        rest bar, the dock, the leave dialog, both rounds, the finish screen
        and its leave dialog), her gym training (26.11.2026; since
        27.11.2026 its blocks: a station started, every <details> open, a ✓
        and its pause bar, an empty station's form, a Kružni set started and
        one being set up, its osvrt's page, an empty one's template
        chooser), since 27.11.2026 the tab Dvoranski treninzi (her open
        termin and her trainings outside a termin still open, a refused
        date's sentence in its form), her profile and the error
        page; sara's gates
        (no plan: the raspored's line, the online list's card, the tab's); a new
        member's profile with its welcome; the trainer's programme, day (each
        exercise open) and /tekstovi in edit mode. Nothing overflows, widens the page or is cut
        (MEASURE); a dialog or a fixed bar stays inside the screen with all
        it holds (DIALOG); no page errors."""
        out, errs = [], []
        base, pid = member_day["base"], member_day["pid"]
        day_s = soon.date().isoformat()
        week = (soon.date() - timedelta(days=soon.weekday())).isoformat()
        skipped = ",".join(f"{day_s}:{k}" for k in ("popunjen", "otkazan", "rezervirano", "zatvoren", "prosao", "prozor",
                                                    "razdoblje"))
        token = auth.make_reset_token("sara@test.local", db.get_user_by_email("sara@test.local").password_hash)
        for w in widths:
            phone, pages = w < 600, []

            def opened(email, w=w, login=False):
                """A guest's page on /login, READY set; email's in the
                account's stored login (logged_in, READY first), on no page
                yet; or, where what follows the login is measured (login:
                ana's osvrt prompt, petra's welcome), logged in through
                /login here, READY first."""
                pg = context(w, None if login else email, ready=True).new_page(); pages.append(pg)
                pg.on("pageerror", lambda e: errs.append(f"{w}px {email}: {e}"))
                pg.on("dialog", lambda dlg: dlg.accept())                   # the player's beforeunload
                if login or not email:
                    pg.goto(server + "/login"); pg.evaluate(READY)
                if login:
                    pg.fill("main input[name=email]", email); pg.fill("main input[name=password]", "lozinka123")
                    with pg.expect_navigation():
                        pg.click("main button[type=submit]")
                return pg

            def measure(pg, where, dialog=None, w=w):
                pg.evaluate("document.fonts.ready")
                out.extend(f"[members {w}px {where}] {p}" for p in pg.evaluate(MEASURE, strict)["problems"])
                if dialog:
                    out.extend(f"[members {w}px {where}] {p}" for p in pg.evaluate(DIALOG, dialog))

            def go(pg, path, where=None, dialog=None, unfold=False, settle=False):
                pg.goto(server + path)
                if settle:                                                  # it focuses a field once loaded (autofocus)
                    pg.wait_for_load_state("networkidle")
                if unfold:                                                  # every <details> open: what a tap shows
                    pg.evaluate("() => document.querySelectorAll('main details').forEach(d => { d.open = true; })")
                    pg.wait_for_timeout(100)
                measure(pg, where or path, dialog)

            def tap(pg, sel, phone=phone):
                pg.locator(sel).first.tap() if phone else pg.locator(sel).first.click()
                pg.wait_for_timeout(250)

            g = opened(None)                                                # a guest
            for path in ("/login", "/signup", "/forgot", f"/reset?token={token}"):
                go(g, path, path.split("?")[0], settle=path != "/signup")
            g.goto(server + "/forgot"); g.fill("main input[name=email]", "nitko@test.local")
            with g.expect_navigation():
                g.click("main button[type=submit]")
            measure(g, "the sent-link page")
            go(g, "/", "/ (the login window)")
            g.evaluate("() => document.querySelector('a[data-auth=login]').click()"); g.wait_for_timeout(250)
            measure(g, "the login window", "#authDlg")
            tap(g, "#authTabSignup"); measure(g, "the login window, Registracija", "#authDlg")

            a = opened("ana@test.local", login=True)                        # ana: the prompt after her login
            if a.locator("#fbPrompt[open]").count():
                measure(a, "the osvrt prompt", "#fbPrompt"); a.keyboard.press("Escape")
            else:
                out.append(f"[members {w}px] no osvrt prompt after ana's login")
            go(a, f"/raspored?week={week}&day={day_s}", "/raspored")
            if phone:                                                       # the sheet, on a row with an action
                tap(a, ".day-col.is-on button.sess-row[data-state]")
                measure(a, "the sheet", "#sheet"); a.keyboard.press("Escape")
            tap(a, "form.unbook button[type=submit]")                       # a ✕: the confirm dialog
            measure(a, "a ✕'s confirm", "#confirmDlg"); a.keyboard.press("Escape")
            if phone:                                                       # the install banner: never on a desktop
                a.evaluate("() => { const b = document.getElementById('a2hs'); b.hidden = false;"
                           " document.getElementById('a2hsIos').hidden = false; }")
                measure(a, "the install banner", "#a2hs")
            go(a, f"/raspored?view=month&month={soon:%Y-%m}", "/raspored (month)")
            go(a, f"/raspored?week={week}&day={day_s}&booked={day_s}&skipped={skipped}&paket=8", "/raspored (report)",
               "#seriesDlg")
            for path in ("/treninzi", f"/treninzi/{pid}", base, "/profil", "/tekstovi"):
                go(a, path, unfold=path == base)                            # the day: each exercise open
            a.goto(server + base)                                           # the player
            with a.expect_navigation():
                tap(a, "main form.go button[type=submit]")
            tap(a, "button.pl-done")                                        # ✓: the rest bar
            measure(a, "a step, its rest bar", "#plRest")
            # the rest skipped at every width (since 7.12.2026: at the 19px text
            # the bar, its two texts of 300 letters, stands over most of a
            # desktop's screen and takes the click meant for ← Natrag)
            a.click("#plRest .pl-rest-skip")
            if w < 1000:
                measure(a, "a step, the dock", ".pl-dock")
            tap(a, "main .pl-line a.act-quiet")                             # ← Natrag: the leave dialog
            measure(a, "a step's leave dialog", "#leaveDlg"); a.keyboard.press("Escape")
            for k in (3, 4):
                go(a, f"{base}/vjezba/{k}", f"round {k - 2}")
            go(a, f"{base}/kraj", "the finish screen")
            tap(a, "header a.brand")
            measure(a, "the finish screen's leave dialog", "#leaveDlg"); a.keyboard.press("Escape")
            a.request.post(server + base + "/odustani")
            gym = f"/dvoranski/trening/{ana_gym}"                           # her gym training (26.11.2026)
            go(a, f"{gym}?blok={ana_s1}", "a gym training's station", unfold=True)
            # a set more and its ✓ (it saves; each width's walk its own row): the pause bar
            a.evaluate("() => document.querySelector('#gt-log .gt-add-set').click()")
            tap(a, "#gt-log tbody tr:last-child .pl-done")
            measure(a, "the gym training, its pause bar", "#plRest")
            a.evaluate("() => { const b = document.querySelector('#plRest .pl-rest-skip'); if (b) b.click(); }")
            go(a, f"{gym}?blok={ana_s2}", "a gym training's empty station")
            go(a, f"{gym}?blok={ana_k}", "a gym training's Kružni set started", unfold=True)
            go(a, gym + "/osvrt", "the gym training's osvrt")
            go(a, f"/dvoranski/trening/{ana_tpl}?blok={ana_setup}", "a Kružni set being set up", unfold=True)
            go(a, f"/dvoranski/trening/{ana_empty}", "an empty gym training's template chooser")
            go(a, "/dvoranski", "the tab Dvoranski treninzi")                # 27.11.2026: what of hers is open
            go(a, "/dvoranski?error=Neispravan datum.", "the tab, a refused date")

            s = opened("sara@test.local")                                   # sara: no plan
            for path in ("/raspored", "/treninzi", "/dvoranski"):
                go(s, path, f"sara {path}")
            n = opened("petra@test.local", login=True)                      # a new member: the profile's welcome
            measure(n, "the welcome")
            t = opened("trener@test.local")                                 # the trainer
            for path in (f"/treninzi/{pid}", base):
                go(t, path, f"trener {path}", unfold=path == base)
            go(t, "/tekstovi", "trener /tekstovi")
            t.evaluate("() => document.getElementById('copyToggle').click()")
            measure(t, "trener /tekstovi edit mode")
            for pg in pages:
                pg.context.close()
        return out + [f"[members] js: {e}" for e in errs]

    def hours_edit(pg):
        """The hours table in edit mode with the walk's texts (fill(): twelve
        rows of 300-character cells): EDIT_HOURS, then Gotovo."""
        pg.click("#copyToggle")
        out = pg.evaluate(EDIT_HOURS)
        pg.click("#copyToggle")
        return out

    ROW = "document.querySelector('#aktualno')"
    STATE = f"() => [{ROW}.scrollLeft, [...document.querySelectorAll('#aktualno + .dots button')].map(d => d.getAttribute('aria-current')).join()]"
    IN_VIEW = f"() => window.scrollTo({{top: scrollY + {ROW}.getBoundingClientRect().top - 60, behavior: 'instant'}})"

    def advance(pg, touch):
        """The announcements move on by themselves (the landing's script), on
        a phone and on a desktop: with their row on the screen (the long texts
        push it below the fold, and off the screen it holds still), the second
        card is in and its dot lit within one tick (5 s) and the glide. A
        person on the row holds it, about a second before the next tick was
        due: on a phone a touch starts the whole delay again, so nothing moves
        for the 2 s after the finger lifts; on a desktop the mouse over the
        row keeps it still, the same 2 s. The mouse starts away from the row,
        or it would hold the row from the start."""
        if not touch:
            pg.mouse.move(0, 0)
        pg.evaluate(IN_VIEW)
        try:
            t = pg.wait_for_function(f"""() => {{ const d = document.querySelectorAll('#aktualno + .dots button');
              return d.length === 2 && d[1].getAttribute('aria-current') === 'true' && {ROW}.scrollLeft > 0 && performance.now(); }}""",
              timeout=8000).json_value()
        except PlaywrightTimeout:
            return [f"the announcements did not move on by themselves in 8 s: {pg.evaluate(STATE)}"]
        pg.wait_for_function(f"() => performance.now() > {t + 3500}")      # the next tick about a second away
        h = pg.locator("#aktualno .event").nth(1).locator("h2").bounding_box()
        x, y = h["x"] + h["width"] / 2, h["y"] + h["height"] / 2
        if touch:
            pg.touchscreen.tap(x, y)
        else:
            pg.mouse.move(x, y)
        before = pg.evaluate(STATE); pg.wait_for_timeout(2000); after = pg.evaluate(STATE)
        how = "a touch" if touch else "the mouse came over them"
        return [] if after == before else [f"the announcements moved within 2 s of {how}: {before} -> {after}"]

    def still():
        """Under reduced motion the announcements never move by themselves
        (a swipe and the dots still work): 6.5 s on, with their row on the
        screen, the first card is still the one in view."""
        ctx = context(390, reduced_motion="reduce")
        pg = ctx.new_page(); pg.goto(server + "/"); pg.evaluate("document.fonts.ready")
        pg.evaluate(IN_VIEW); pg.wait_for_timeout(6500); seen = pg.evaluate(STATE)
        ctx.close()
        return [] if seen == [0, "true,false"] else [f"[reduced motion 390px] the announcements moved by themselves: {seen}"]

    def banner():
        """The install banner (base.html) asks again a week after it was
        dismissed, until the app is installed. On an iPhone it shows at load
        (the share-sheet steps, no native prompt to wait for), so each case
        is one reload, from the second page on: dismissed with its ✕ just
        now, or six days ago, it stays away; eight days ago, or the old "no"
        (one dismissal was for good before 16.10.2026), it is back; and
        "installed" (the native prompt accepted) keeps it away. ivan has no
        phone number, so since 26.11.2026 the phone reminder would come
        first (tests/test_kao.py): dismissed this week, it is out of the
        way, and the install banner is what this measures."""
        out, ctx = [], context(390, user_agent=IPHONE)
        pg = ctx.new_page()
        pg.goto(server + "/login"); pg.evaluate("localStorage.setItem('qmt-phone', String(Date.now()))")
        pg.fill("main input[name=email]", "ivan@test.local"); pg.fill("main input[name=password]", "lozinka123")
        with pg.expect_navigation():
            pg.click("main button[type=submit]")
        pg.goto(server + "/prehrana")                 # the second page with the banner: it asks
        if not pg.locator("#a2hs").is_visible():
            out.append("not shown on the second page")
        pg.click("#a2hs .a2hs-x"); stored = pg.evaluate("localStorage.getItem('qmt-a2hs')"); pg.reload()
        if pg.locator("#a2hs").is_visible() or not (stored or "").isdigit():
            out.append(f"dismissed with its ✕ ({stored!r} stored), it is back at once")
        for when, value, back in (("six days ago", "Date.now() - 6 * 864e5", False), ("eight days ago", "Date.now() - 8 * 864e5", True),
                                  ('with the old "no"', "'no'", True), ('as "installed"', "'installed'", False)):
            pg.evaluate(f"localStorage.setItem('qmt-a2hs', String({value}))"); pg.reload()
            if pg.locator("#a2hs").is_visible() != back:
                out.append(f"dismissed {when}, it is {'still away' if back else 'back'}")
        ctx.close()
        return [f"[install banner 390px] {p}" for p in out]

    def walk(email, widths, label, strict=True, lines=False, switch=(), auto=(), photos=(), adds=(), one_line=False,
             hours=()):
        problems = []
        for w in widths:
            phone = w < 600
            ctx = context(w, email)
            pg = ctx.new_page(); errs = []; pg.on("pageerror", lambda e: errs.append(str(e)))
            for path in PAGES if email else ("/",):
                pg.goto(server + path); pg.evaluate("document.fonts.ready")
                where = f"[{label} {email or 'guest'} {w}px {path}]"
                problems += [f"{where} {p}" for p in pg.evaluate(MEASURE, strict)["problems"]]
                if path != "/":
                    continue
                # a member with no phone number has the phone reminder
                # (26.11.2026) over the landing, measured above with its long
                # texts: dismissed with its ✕ before the switches are pressed
                if pg.locator("#phoneCard").is_visible():
                    pg.click("#phoneCard .phone-x")
                if lines:
                    problems += [f"{where} {p}" for p in pg.evaluate(EVENT_TEXT)]
                problems += [f"{where} {p}" for p in pg.evaluate(LANDING, [w, strict])]
                problems += [f"{where} {p}" for p in pg.evaluate(AKTUALNO, [w, one_line])]
                problems += [f"{where} {p}" for p in pg.evaluate(PHOTO)]
                if w in auto:                               # the announcements moving by themselves, on a phone and a desktop
                    problems += [f"{where} {p}" for p in advance(pg, phone)]
                if not all(pg.locator(f"{sec} .period").is_visible() for sec in ("#usluge", "#dvorana")):
                    problems.append(f"{where} no Mjesečno / Godišnje switch under each row"); continue
                problems += [f"{where} on load: {p}" for p in pg.evaluate(PERIOD, ["year", "month"])]   # the tiers yearly, the gym monthly
                # each switch flips its own section only: each pressed both
                # ways, the same checks after every press. The tiers'
                # Mjesečno with the gym on Godišnje, and the gym's Mjesečno
                # with the tiers on Godišnje: a press that reached the other
                # section would show. The last press leaves both as they loaded.
                for sec, period, now in (("#dvorana", "year", ["year", "year"]), ("#usluge", "month", ["month", "year"]),
                                         ("#usluge", "year", ["year", "year"]), ("#dvorana", "month", ["year", "month"])):
                    pg.click(f'{sec} .period button[data-period="{period}"]')
                    did = f"{where} {sec} {period}:"
                    problems += [f"{did} {p}" for p in pg.evaluate(PERIOD, now)]
                    problems += [f"{did} {p}" for p in pg.evaluate(MEASURE, strict)["problems"]]
                    problems += [f"{did} {p}" for p in pg.evaluate(LANDING, [w, strict])]
                if w in hours:                              # the editor's hours table in edit mode, long cells
                    problems += [f"{where} hours: {p}" for p in hours_edit(pg)]
                if w in photos:                             # the editor's photo pills, on a phone
                    problems += [f"{where} photo: {p}" for p in photo_edit(pg)]
                if w in switch:                             # the editor's switch, on a phone and a wide screen
                    problems += [f"{where} switch: {p}" for p in flip(pg)]
                if w in adds:                               # the editor adds a card and deletes it, likewise
                    problems += [f"{where} add/delete: {p}" for p in add_drop(pg)]
            problems += [f"[{label} {w}px] js: {e}" for e in errs]
            ctx.close()
        return problems

    with sync_playwright() as pw:
        browser = pw.chromium.launch()                # the one browser (context(), logged_in())
        photo_on()                                    # the default texts, the first announcement over a photo:
        problems = walk(None, (900, 1280), "defaults", one_line=True)   # a plain one is one line on a wide screen
        problems += gym_rows()                        # the gym's cards added, hidden and deleted (the default texts)
        problems += hours_rows()                      # the hours' rows removed, added and emptied (the default rows)
        problems += emptied()                         # an emptied text stays empty, a number does not (the default texts)
        problems += extra_lines()                     # a line added under PRO's bullets and the headline, then removed
        fill(words)                                   # long texts: 300 characters, lists of 12 (the extra lines 12 of 300), the hours 12 rows
        problems += walk(None, (360, 390, 900, 1280), "words", auto=(390, 1280))
        problems += still()                           # under reduced motion: never by themselves
        problems += walk("trener@test.local", (360, 390, 900, 1280), "words", switch=(390, 1280), photos=(390,),
                         adds=(390, 1280), hours=(390,))
        problems += walk("ivan@test.local", (360, 1280), "words")
        problems += karton((360, 390, 900, 1280))     # the karton's three views, every form open, the editor's panel
        problems += members((360, 390, 900, 1280))    # every member page, its dialogs and bars (25.11.2026)
        problems += cjenik(words)                     # Cjenik, with services of the gym owner's own (1.12.2026)
        problems += banner()                          # the install banner's week between asks
        db.set_announcement_field(one, "body", LINES, None)   # line breaks: the first announcement's text in three lines
        problems += walk(None, (390, 1280), "lines", lines=True)
        problems += walk("trener@test.local", (390,), "lines", lines=True)
        fill(lambda n: "W" * n)                       # one unbreakable word: must wrap, never widen
        problems += walk("trener@test.local", (360, 1280), "one-word", strict=False, hours=(360,))
        problems += cjenik(lambda n: "W" * n, strict=False)
        problems += karton((360, 1280), strict=False)
        problems += members((360, 1280), strict=False)
        problems += [f"[login] js: {e}" for e in login_errs]
        browser.close()
    print("\n".join(problems))
    assert not problems, f"{len(problems)} layout problems, listed above"


# Each card's ↑ / ↓ in edit mode (the ↑ / ↓ walk): side by side on one
# line, 32px at least, the first card's ↑ and the last one's ↓ disabled,
# and above a photo's gradient: a press at an arrow's middle reaches it
# (each brought into view first, where elementFromPoint looks: at once,
# not by base.html's smooth scroll). "Obriši najavu" the same (drop): on a
# photo card it sat under the gradient until 29.10.2026, out of reach.
ARROWS = r"""() => [...document.querySelectorAll('#aktualno .event')].map(card => {
  const [up, down] = card.querySelectorAll('.ed-ann-mv > .ed-mv'), [u, d] = [up, down].map(b => b.getBoundingClientRect());
  const reach = b => { b.scrollIntoView({block: 'center', behavior: 'instant'}); const r = b.getBoundingClientRect();
    return document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2) === b; };
  return {id: card.id, line: Math.abs(u.top - d.top) < 0.5 && d.left >= u.right,
          big: [u.width, u.height, d.width, d.height].every(x => x >= 32), disabled: [up.disabled, down.disabled],
          reach: reach(up) && reach(down), drop: reach(card.querySelector('.ed-ann-x > button')),
          photo: card.classList.contains('has-img')};
})"""
MOVED = r"""() => ({editing: document.body.classList.contains('editing'), hash: location.hash,
  order: [...document.querySelectorAll('#aktualno .event')].map(c => c.id), once: sessionStorage.getItem('qmt-editing-once'),
  top: document.getElementById(location.hash.slice(1)).getBoundingClientRect().top,
  pill: document.querySelector('.topbar').getBoundingClientRect().bottom, half: innerHeight / 2})"""


def test_the_editor_moves_a_card_in_a_browser(server):
    """The editor's ↑ / ↓ in a browser (29.10.2026), with the gym owner's
    five cards, the third over a photo, at 360, 390 (touch) and 1280px.
    Outside edit mode they take no room. In edit mode each card's two
    arrows sit side by side on one line, 32px at least, the first card's ↑
    and the last one's ↓ disabled, the photo card's above its gradient
    (a press reaches them), and nothing overflows: the page, the hero, the
    row, every pill inside its card (EDIT_ROW). ↓ on the first card brings
    the page back in edit mode (the one-shot flag) at /#najava-<id>, the
    two cards swapped, the moved card in view under the floating pill; ↑
    puts it back. At 390px the photo card moves up and back the same way.
    No page errors."""
    pytest.importorskip("playwright")
    from playwright.sync_api import TimeoutError as PlaywrightTimeout, sync_playwright
    make_user("trener@test.local", is_trainer=True)
    ids = five()
    config.MEDIA_DIR.mkdir(parents=True, exist_ok=True)                    # the third over a photo (this
    name = f"aktualno-{ids[2]}-0123456789abcdef.jpg"                         # test's own MEDIA_DIR)
    Image.new("RGB", (1600, 900), (70, 92, 112)).save(config.MEDIA_DIR / name, "JPEG", quality=82)
    db.set_announcement_image(ids[2], name)
    order = lambda: [a.id for a in db.announcements(all=True)]
    problems: list[str] = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for w in (360, 390, 1280):
            phone = w < 600
            ctx = browser.new_context(viewport={"width": w, "height": 900}, has_touch=phone, is_mobile=phone)
            pg = ctx.new_page(); errs: list[str] = []
            pg.on("pageerror", lambda e: errs.append(f"page error: {e}"))
            pg.on("console", lambda m: errs.append(f"console: {m.text}") if m.type == "error" else None)
            where = f"[↑ / ↓ {w}px]"

            def check(ok: bool, what: str) -> None:
                if not ok:
                    problems.append(f"{where} {what}")

            def press(card: int, way: str) -> dict:
                """An arrow pressed (a finger on a phone, the mouse on a
                desktop) and the page that comes back, at the card."""
                try:
                    with pg.expect_navigation(timeout=10000):
                        arrow = pg.locator(f"#najava-{card} .ed-mv[value={way}]")
                        arrow.tap(timeout=5000) if phone else arrow.click(timeout=5000)
                except PlaywrightTimeout:
                    problems.append(f"{where} {way} on card {card}: the press did not reach it, or no page came back")
                    return {}
                pg.wait_for_load_state("networkidle"); pg.wait_for_timeout(150)   # the fragment's scroll lands
                state = pg.evaluate(MOVED)
                check(state["editing"] and state["once"] is None, f"after {way} the page is not in edit mode: {state}")
                check(state["hash"] == f"#najava-{card}", f"after {way} the address is {pg.url}")
                check(state["pill"] <= state["top"] < state["half"], f"after {way} the card is not in view under the pill: {state}")
                problems.extend(f"{where} after {way}: {p}" for p in pg.evaluate(EDIT_ROW))
                return state

            pg.goto(server + "/login"); pg.fill("main input[name=email]", "trener@test.local")
            pg.fill("main input[name=password]", "lozinka123"); pg.click("main button[type=submit]")
            pg.wait_for_load_state("networkidle")
            pg.goto(server + "/"); pg.wait_for_load_state("networkidle"); pg.evaluate("document.fonts.ready")
            hidden = "[...document.querySelectorAll('.ed-ann-mv')].every(f => getComputedStyle(f).display === 'none')"
            check(pg.evaluate(hidden), "the arrows show outside edit mode")
            pg.click("#copyToggle")
            problems += [f"{where} {p}" for p in pg.evaluate(EDIT_ROW)]
            seen = pg.evaluate(ARROWS)
            check([c["id"] for c in seen] == [f"najava-{i}" for i in ids], f"the cards: {[c['id'] for c in seen]}")
            check([c["photo"] for c in seen] == [False, False, True, False, False], "the third card is not over its photo")
            for n, c in enumerate(seen):
                check(c["line"] and c["big"] and c["reach"], f"card {n + 1}'s arrows: {c}")
                check(c["drop"], f"card {n + 1}'s Obriši najavu is out of reach: {c}")
                check(c["disabled"] == [n == 0, n == len(seen) - 1], f"card {n + 1}'s arrows disabled: {c['disabled']}")

            state = press(ids[0], "dolje")                                  # ↓ on the first card
            check(state.get("order", [])[:2] == [f"najava-{ids[1]}", f"najava-{ids[0]}"], f"after ↓ the page: {state}")
            check(order() == [ids[1], ids[0], *ids[2:]], f"after ↓ the rows: {order()}")
            press(ids[0], "gore")                                           # and back
            check(order() == ids, f"after ↑ the rows: {order()}")
            if w == 390:                                                    # the photo card's, a finger's press
                state = press(ids[2], "gore")
                check(order() == [ids[0], ids[2], ids[1], *ids[3:]] and state.get("order", [None])[1] == f"najava-{ids[2]}",
                      f"after ↑ on the photo card: {order()}")
                press(ids[2], "dolje")
                check(order() == ids, f"after ↓ on the photo card: {order()}")
            pg.click("#copyToggle")                                         # Gotovo: no room for them again
            check(pg.evaluate(hidden), "the arrows show after Gotovo")
            problems += [f"{where} {e}" for e in errs]
            ctx.close()
        browser.close()
    print("\n".join(problems))
    assert not problems, f"{len(problems)} problems, listed above"


def test_the_karton_is_edited_in_place_on_a_phone(server):
    """The karton's texts edited in place (25.11.2026), at 390px on a touch
    screen. The trainer on his own karton turns edit mode on: the panel "Svi
    tekstovi kartona" shows under the diary, and every karton text has its
    span in the document. A tap on a heading ("Tjelesna masa") opens it, its
    label in the bar; retyped and saved, it is stored. A tap on a button's
    words ("Upiši") opens them and does not open the weight's form, nor does
    a space typed into them (the browser "clicks" a button at a space:
    base.html keeps the open text's button still); saved, stored. A tap on a
    <summary>'s words ("prikaži sve") does not open its <details>, nor a
    space typed; nor does a tap on the height's "upiši" (since 26.11.2026
    the karton's own toggle, where a link to /profil was) open its form,
    nor a space typed. A tap on a row of the panel (the weight row's confirm title, an
    attribute on the page) opens it; saved, stored. Reloaded (edit mode
    off), each shows: the heading, the button, the confirm's title on his
    weight rows' forms; and ivan, a member, reads the same words on his own
    karton, with no editor markup. The page never scrolls sideways; no page
    errors."""
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright
    trener = make_user("trener@test.local", is_trainer=True); ivan = make_user("ivan@test.local", plans=("grupni",))
    today = config.today()
    for k in range(14):                                                    # past twelve: "prikaži sve"
        db.set_weight(trener, today - timedelta(days=k), Decimal(80))
    db.set_weight(ivan, today, Decimal(82))
    problems, errs = [], []
    overflow = "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"

    def check(ok: bool, what: str) -> None:
        if not ok:
            problems.append(what)

    def bar() -> str:
        return "" if pg.locator("#copyBar").is_hidden() else pg.locator("#copyBar .cb-label").inner_text()

    def saved(key: str, text: str) -> None:
        """Spremi, then the bar gone and the text stored."""
        pg.tap("#cbSave")
        try:
            pg.wait_for_function("() => document.getElementById('copyBar').hidden", timeout=5000)
        except Exception:
            problems.append(f"{key}: Spremi did not close the bar")
        check(db.copy_texts().get(key) == text, f"{key} stored {db.copy_texts().get(key)!r}")

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
        pg = ctx.new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(server + "/login"); pg.evaluate("() => { localStorage.setItem('qmt-a2hs', 'installed'); localStorage.setItem('qmt-phone', String(Date.now())); }")
        pg.fill("main input[name=email]", "trener@test.local"); pg.fill("main input[name=password]", "lozinka123")
        pg.click("main button[type=submit]"); pg.wait_for_load_state("networkidle")
        pg.goto(server + "/karton"); pg.wait_for_load_state("networkidle"); pg.evaluate("document.fonts.ready")
        check(pg.evaluate(overflow) == 0 and not pg.is_visible(".k-texts"), "out of edit mode: an overflow, or the panel")
        pg.tap("#copyToggle")
        check(pg.is_visible(".k-texts"), "edit mode: no panel")
        keys = pg.evaluate("() => [...new Set([...document.querySelectorAll('[data-copy^=\"karton.\"]')].map(e => e.dataset.copy))]")
        check(sorted(keys) == sorted(KARTON), f"karton texts with no span: {sorted(set(KARTON) - set(keys))}")

        heading = pg.locator("#masa-h .ed")                                # a heading
        heading.tap()
        check(bar() == "Karton · masa: naslov", f"a tap on the heading: the bar says {bar()!r}")
        heading.fill("Masa tijela")
        saved("karton.weight.title", "Masa tijela")

        words = pg.locator("#masa .kc-head .act .ed")                     # a button's words
        words.tap()
        check(bar() == "Karton · masa: gumb Upiši" and not pg.is_visible("#masa > form.le-edit"),
              f"a tap on Upiši's words: the bar {bar()!r}, the form open {pg.is_visible('#masa > form.le-edit')}")
        pg.keyboard.type(" sada")
        check(not pg.evaluate("() => document.getElementById('masa').classList.contains('editing')"),
              "a space typed into Upiši's words opened the weight's form")
        saved("karton.weight.add", "Upiši sada")

        more = pg.locator("#masa details.sets > summary .ed")             # a <summary>'s words
        more.tap(); pg.keyboard.type(" x")
        check(bar() == "Karton · masa: starije unose prikaži sve"
              and not pg.evaluate("() => document.querySelector('#masa details.sets').open"),
              "a tap and a space on prikaži sve opened its details")
        pg.tap("#cbCancel")
        check(more.text_content() == "prikaži sve", f"Odustani left {more.text_content()!r}")

        # a number's label (6.12.2026: the height and the mass alike under
        # theirs, the height's toggle gone into the card's one form)
        label = pg.locator("#masa .ms-stats dt .ed").first
        label.tap()
        check(bar() == "Karton · masa: oznaka Visina", f"a tap on the height's label: the bar {bar()!r}")
        pg.tap("#cbCancel")

        row = pg.locator('.k-texts [data-copy="karton.confirm.weight_title"]')   # a row of the panel
        row.scroll_into_view_if_needed(); row.tap()
        check(bar() == "Karton · brisanje mase: naslov", f"a tap on the panel's row: the bar says {bar()!r}")
        row.fill("Obrisati mjerenje?")
        saved("karton.confirm.weight_title", "Obrisati mjerenje?")
        check(pg.evaluate(overflow) == 0, f"edit mode overflows by {pg.evaluate(overflow)}px")

        pg.reload(); pg.wait_for_load_state("networkidle")                  # edit mode off: each shows
        for email, page in (("trener@test.local", pg), ("ivan@test.local", None)):
            if page is None:
                page = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True).new_page()
                page.on("pageerror", lambda e: errs.append(str(e)))
                page.goto(server + "/login"); page.fill("main input[name=email]", email)
                page.fill("main input[name=password]", "lozinka123"); page.click("main button[type=submit]")
                page.wait_for_load_state("networkidle"); page.goto(server + "/karton"); page.wait_for_load_state("networkidle")
            seen = page.evaluate("""() => [document.getElementById('masa-h').textContent,
              document.querySelector('#masa .kc-head .act').textContent.trim(),
              [...new Set([...document.querySelectorAll('#masa form[data-confirm-title]')].map(f => f.dataset.confirmTitle))],
              document.body.classList.contains('editing'), document.querySelectorAll('[data-copy]').length > 0]""")
            check(seen == ["Masa tijela", "Upiši sada", ["Obrisati mjerenje?"], False, email.startswith("trener")],
                  f"{email} after the edits: {seen}")
            check(page.evaluate(overflow) == 0, f"{email}: the karton overflows by {page.evaluate(overflow)}px")
        browser.close()
    print("\n".join(problems + errs))
    assert not problems and not errs, f"{len(problems + errs)} problems, listed above"


def test_the_gym_cards_stand_in_even_rows(server):
    """The owner, of his landing's three gym cards and one under them at the
    left (30.11.2026): "lets put the rehab together with reformer in the
    second row. This is asymmetrical and ugly." On a computer (1280 and
    900px) four are two rows of two, in their order; one to three stand in
    one row, five to eight three to a row, a short last row centred; every
    card of one width, at most 380px, never one wrapped by a rounding, the
    prices level in each row. The trainer's edit mode counts a hidden card
    too: four, one of them off, are three to a visitor and two rows of two
    to him. On a phone they stay one swipe row."""
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright
    make_user("trener@test.local", is_trainer=True)
    problems, errs = [], []

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        pages = {}
        for w in (1280, 1101, 900, 390):
            pg = browser.new_context(viewport={"width": w, "height": 900}, has_touch=w < 600, is_mobile=w < 600).new_page()
            pg.on("pageerror", lambda e, w=w: errs.append(f"{w}px: {e}"))
            pages[w] = pg
        ids = []
        for n in range(1, db.MAX_GYM_CARDS + 1):
            ids.append(db.add_gym_card(None).id)
            db.set_gym_card_field(ids[-1], "title", f"Ponuda {n}", None)
            for w, pg in pages.items():
                pg.goto(server + "/"); pg.wait_for_load_state("networkidle"); pg.evaluate("document.fonts.ready")
                problems += [f"{w}px, {n} cards: {p}" for p in pg.evaluate(GYM, n)]
                seen = pg.evaluate("[...document.querySelectorAll('#dvorana .offer h3')].map(h => h.textContent.trim())")
                if seen != [f"Ponuda {k}" for k in range(1, n + 1)]:
                    problems.append(f"{w}px, {n} cards: their order {seen}")
        for card_id in ids[4:]:
            db.delete_gym_card(card_id)
        db.set_gym_card_shown(ids[1], False)                           # four, one off
        pg = pages[1280]
        pg.goto(server + "/login")
        pg.fill("main input[name=email]", "trener@test.local"); pg.fill("main input[name=password]", "lozinka123")
        pg.click("main button[type=submit]"); pg.wait_for_load_state("networkidle")
        pg.goto(server + "/"); pg.wait_for_load_state("networkidle")
        problems += [f"the trainer, one off: {p}" for p in pg.evaluate(GYM, 3)]
        pg.click("#copyToggle")
        tops = pg.evaluate("[...document.querySelectorAll('#dvorana .offer')].map(c => Math.round(c.getBoundingClientRect().top))")
        if len(tops) != 4 or tops[0] != tops[1] or tops[2] != tops[3] or tops[1] >= tops[2]:
            problems.append(f"edit mode, four with one off: their tops {tops}")
        browser.close()
    print("\n".join(problems + errs))
    assert not problems and not errs, f"{len(problems + errs)} problems, listed above"


def test_the_raspored_and_the_player_are_edited_in_place_on_a_phone(server):
    """The member pages' texts edited in place (25.11.2026), at 390px on a
    touch screen. The trainer on /raspored turns edit mode on: a tap on the
    heading opens it, its label in the bar; retyped and saved, it is stored.
    A tap on a termin's "Polaznici" (a word inside the row, which is a link
    to its roster; the desktop's "idući tjedan →" until 30.11.2026, when
    the phone's week buttons went) opens it and does not follow the link,
    nor does a space typed into it; saved, stored. In the player, on a normal step, a tap on Spremi's words
    opens them, and neither the tap nor a space typed sends the set log (no
    set is saved, the page stays); saved, stored. A tap on "← Natrag"'s
    words (a link that leaves the pass) opens them, and not the leave
    dialog. Reloaded (edit mode off),
    each shows; and ivan, a member, reads the same words on his raspored
    (its heading; the roster's word is staff's) and his player, with no
    editor markup. Nothing scrolls sideways, in edit
    mode or out of it; no page errors."""
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright
    make_user("trener@test.local", is_trainer=True); ivan = online_member("ivan@test.local")
    d = online_day()
    at = datetime.now(config.TZ) + timedelta(days=2)
    db.book(ivan, db.add_oneoff_session("Grupni trening", at, 60, 8, None))
    its_day = f"/raspored?week={at.date() - timedelta(days=at.weekday())}&day={at.date()}"
    problems, errs = [], []
    overflow = "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"

    def check(ok: bool, what: str) -> None:
        if not ok:
            problems.append(what)

    def opened(browser, email: str):
        pg = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True).new_page()
        pg.on("pageerror", lambda e: errs.append(f"{email}: {e}"))
        pg.on("dialog", lambda dlg: dlg.accept())                 # the player's beforeunload, after a tap
        pg.goto(server + "/login"); pg.evaluate("() => { localStorage.setItem('qmt-a2hs', 'installed'); localStorage.setItem('qmt-phone', String(Date.now())); }")
        pg.fill("main input[name=email]", email); pg.fill("main input[name=password]", "lozinka123")
        pg.click("main button[type=submit]"); pg.wait_for_load_state("networkidle")
        return pg

    def bar(pg) -> str:
        return "" if pg.locator("#copyBar").is_hidden() else pg.locator("#copyBar .cb-label").inner_text()

    def saved(pg, key: str, text: str) -> None:
        pg.tap("#cbSave")
        try:
            pg.wait_for_function("() => document.getElementById('copyBar').hidden", timeout=5000)
        except Exception:
            problems.append(f"{key}: Spremi did not close the bar")
        check(db.copy_texts().get(key) == text, f"{key} stored {db.copy_texts().get(key)!r}")

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        pg = opened(browser, "trener@test.local")
        pg.goto(server + its_day); pg.wait_for_load_state("networkidle"); pg.evaluate("document.fonts.ready")
        start = pg.url
        check(pg.evaluate(overflow) == 0, f"/raspored overflows by {pg.evaluate(overflow)}px")
        pg.tap("#copyToggle")
        heading = pg.locator(".week-head h1 .ed")                            # a heading
        heading.tap()
        check(bar(pg) == "Raspored: naslov", f"a tap on the heading: the bar says {bar(pg)!r}")
        heading.fill("Termini")
        saved(pg, "raspored.head.title", "Termini")
        words = pg.locator('.day-col.is-on a.sess-row .rs .ed')              # Polaznici, in the row to the roster
        words.tap(); pg.wait_for_timeout(300)
        check(pg.url == start and bar(pg) == "Raspored · termin: trenerov gumb Polaznici",
              f"a tap on the link's words: {pg.url}, the bar {bar(pg)!r}")
        pg.keyboard.type(" sada"); pg.wait_for_timeout(300)
        check(pg.url == start, f"a space typed into the link's words followed it: {pg.url}")
        saved(pg, "raspored.trainer.roster", "Polaznici sada")
        check(pg.evaluate(overflow) == 0, f"/raspored in edit mode overflows by {pg.evaluate(overflow)}px")

        pg.goto(server + d["base"]); pg.wait_for_load_state("networkidle")  # the player, a normal step
        with pg.expect_navigation():
            pg.tap("main form.go button[type=submit]")
        pg.wait_for_load_state("networkidle"); step = pg.url
        log = db.open_pass(db.get_user_by_email("trener@test.local").id, d["did"])
        pg.tap("#copyToggle")
        spremi = pg.locator("#plLog .pl-save .ed")
        spremi.tap(); pg.wait_for_timeout(300)
        check(bar(pg) == "Trening · vježba: gumb Spremi" and pg.url == step,
              f"a tap on Spremi's words: the bar {bar(pg)!r}, the page {pg.url}")
        pg.keyboard.type(" sada"); pg.wait_for_timeout(400)
        check(pg.url == step and not db.get_pass(log.id, log.user_id).done_items,
              f"a space typed into Spremi's words sent the set log: {pg.url}")
        saved(pg, "player.step.save", "Spremi sada")
        back = pg.locator(".pl-line a.act-quiet .ed")                       # ← Natrag: a link that leaves the pass
        back.tap(); pg.wait_for_timeout(300)
        check(bar(pg) == "Trening · traka: poveznica Natrag" and pg.url == step
              and not pg.locator("#leaveDlg[open]").count(),
              f"a tap on ← Natrag's words: the bar {bar(pg)!r}, the page {pg.url}, the leave dialog open "
              f"{pg.locator('#leaveDlg[open]').count()}")
        pg.tap("#cbCancel")
        check(pg.evaluate(overflow) == 0, f"the player in edit mode overflows by {pg.evaluate(overflow)}px")
        pg.tap("#copyToggle")

        for email in ("trener@test.local", "ivan@test.local"):             # out of edit mode, and a member
            page = pg if email.startswith("trener") else opened(browser, email)
            if page is pg:                                                 # the player left him in the member view
                page.request.post(server + "/pogled", form={"view": "admin"})
            page.goto(server + its_day); page.wait_for_load_state("networkidle")
            seen = page.evaluate("""() => [document.querySelector('.week-head h1').textContent,
              [...document.querySelectorAll('.day-col.is-on a.sess-row .rs > span:first-child')].map(s => s.textContent.trim()).join(),
              document.body.classList.contains('editing'), document.querySelectorAll('[data-copy]').length > 0]""")
            staff = email.startswith("trener")
            check(seen == ["Termini", "Polaznici sada 1/8" if staff else "", False, staff], f"{email} /raspored: {seen}")
            check(page.evaluate(overflow) == 0, f"{email}: /raspored overflows by {page.evaluate(overflow)}px")
            if email.startswith("ivan"):
                page.goto(server + d["base"]); page.wait_for_load_state("networkidle")
                with page.expect_navigation():
                    page.tap("main form.go button[type=submit]")
                page.wait_for_load_state("networkidle")
            else:
                page.goto(step); page.wait_for_load_state("networkidle")
            label = page.evaluate("() => document.querySelector('#plLog .pl-save').textContent.trim()")
            check(label == "Spremi sada", f"{email}: the player's Spremi says {label!r}")
            check(page.evaluate(overflow) == 0, f"{email}: the player overflows by {page.evaluate(overflow)}px")
        browser.close()
    print("\n".join(problems + errs))
    assert not problems and not errs, f"{len(problems + errs)} problems, listed above"


def test_the_texts_page_searches_as_it_is_typed_and_edits_in_place(server):
    """/tekstovi in a browser (25.11.2026), at 390px on a touch screen and at
    1280px. Its search shows with the script: every plain text's row is
    there; a word typed keeps the rows whose label or text holds it, folded
    ("cucnju" and "čučnju" keep the same rows), every word typed counting,
    and the count says "N od <all> · prikaži sve"; a page with no row kept
    goes, its heading too; nothing kept says "Nijedan tekst ne odgovara
    traženju „…”."; "prikaži sve" clears the box and every row is back. In
    edit mode a tap on a row's text (a confirm's title, on no page a
    staff member opens) opens it, its label in the bar; retyped and saved,
    it is stored, and ivan's raspored carries it in its confirm. The
    search reads the text as it is now. Nothing scrolls sideways; no page
    errors."""
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright
    from qmt.models import fold
    make_user("trener@test.local", is_trainer=True); ivan = make_user("ivan@test.local", plans=("grupni",))
    db.book(ivan, db.add_oneoff_session("Grupni trening", datetime.now(config.TZ) + timedelta(days=2), 60, 8, None))
    listed = copy.text_pages(False)                                                   # no card payments here
    plain = [k for *_, areas in listed for _, keys in areas for k in keys]            # the page's order
    problems, errs = [], []
    overflow = "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
    SEEN = """() => ({rows: [...document.querySelectorAll('.tx-row')].filter(r => r.offsetParent).map(r => r.querySelector('.ed').dataset.copy),
      pages: [...document.querySelectorAll('.tx-page')].filter(p => !p.hidden).length,
      count: document.querySelector('.tx-found').hidden ? null : document.querySelector('.tx-found').textContent.trim(),
      none: document.querySelector('.tx-none').hidden ? null : document.querySelector('.tx-none').textContent.trim()})"""

    def want(typed: str) -> list[str]:
        words = fold(typed).split()
        return [k for k in plain if all(w in fold(copy.SLOTS[k].label + " " + (db.copy_texts().get(k, copy.SLOTS[k].default)))
                                        for w in words)]

    def check(ok: bool, what: str) -> None:
        if not ok:
            problems.append(what)

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for w in (390, 1280):
            phone = w < 600
            pg = browser.new_context(viewport={"width": w, "height": 844}, has_touch=phone, is_mobile=phone).new_page()
            pg.on("pageerror", lambda e, w=w: errs.append(f"{w}px: {e}"))
            pg.goto(server + "/login"); pg.fill("main input[name=email]", "trener@test.local")
            pg.fill("main input[name=password]", "lozinka123"); pg.click("main button[type=submit]")
            pg.wait_for_load_state("networkidle")
            pg.goto(server + "/tekstovi"); pg.wait_for_load_state("networkidle"); pg.evaluate("document.fonts.ready")
            where = f"[/tekstovi {w}px]"
            box = pg.locator("form.tx-search input")
            check(box.is_visible() and pg.evaluate(SEEN) == {"rows": plain, "pages": len(listed), "count": None,
                                                              "none": None}, f"{where} on load: the box or the rows")
            for typed in ("cucnju", "čučnju", "raspored gumb", "Rezerviraj"):
                box.fill(typed)
                seen, rows = pg.evaluate(SEEN), want(typed)
                pages = sum(1 for *_, areas in listed if any(k in rows for _, keys in areas for k in keys))
                check(rows and seen == {"rows": rows, "pages": pages, "count": f"{len(rows)} od {len(plain)} · prikaži sve",
                                        "none": None}, f"{where} {typed!r}: {seen['count']}, {len(seen['rows'])} rows of {len(rows)}")
                check(pg.evaluate(overflow) == 0, f"{where} {typed!r}: overflows by {pg.evaluate(overflow)}px")
            check(want("cucnju") == want("čučnju"), "folded letters find different rows")
            box.fill("xyzzy")
            check(pg.evaluate(SEEN) == {"rows": [], "pages": 0, "count": f"0 od {len(plain)} · prikaži sve",
                                        "none": "Nijedan tekst ne odgovara traženju „xyzzy”."}, f"{where} nothing kept: {pg.evaluate(SEEN)}")
            pg.locator(".tx-found a").tap() if phone else pg.click(".tx-found a")
            check(box.input_value() == "" and pg.evaluate(SEEN)["rows"] == plain, f"{where} prikaži sve left {box.input_value()!r}")
            if w == 390:                                                    # an edit made here, on a phone
                pg.tap("#copyToggle")
                row = pg.locator('.tx-row [data-copy="raspored.confirm.cancel_title"]')
                row.scroll_into_view_if_needed(); row.tap()
                label = pg.locator("#copyBar .cb-label").inner_text()
                check(label == copy.SLOTS["raspored.confirm.cancel_title"].label, f"{where} the bar says {label!r}")
                row.fill("Otkazati termin?")
                pg.tap("#cbSave")
                pg.wait_for_function("() => document.getElementById('copyBar').hidden", timeout=5000)
                check(db.copy_texts().get("raspored.confirm.cancel_title") == "Otkazati termin?",
                      f"{where} stored {db.copy_texts().get('raspored.confirm.cancel_title')!r}")
                check(pg.evaluate(overflow) == 0, f"{where} edit mode overflows by {pg.evaluate(overflow)}px")
                pg.tap("#copyToggle")
                box.fill("otkazati termin")                                 # the text as it is now
                check("raspored.confirm.cancel_title" in pg.evaluate(SEEN)["rows"], f"{where} the edited text is not found")
            pg.context.close()
        browser.close()
    mine = client_for("ivan@test.local").get("/raspored").text
    check('data-confirm-title="Otkazati termin?"' in mine, "ivan's raspored does not carry the edited confirm's title")
    print("\n".join(problems + errs))
    assert not problems and not errs, f"{len(problems + errs)} problems, listed above"


def test_the_clanarine_add_form_shows_the_select_that_fits_the_plan(server):
    """/clanarine's add form in a browser at 1280px, as the trainer: the
    plan chosen decides which of its two tier selects shows, Treninga
    mjesečno for grupni, Paket (the online plan's QMove tiers) for online,
    neither for another plan, on load and at every change (the page's
    script). Without JavaScript both show, as before. No page errors."""
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright
    make_user("trener@test.local", is_trainer=True)
    uid = make_user("ivan@test.local")                # no plan: every plan to add, grupni first
    form = f'form[action="/clanarine/{uid}/uplata"]:has(select[name="plan"])'
    seen, errs = [], []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for js in (True, False):
            ctx = browser.new_context(viewport={"width": 1280, "height": 900}, java_script_enabled=js)
            pg = ctx.new_page(); pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(server + "/login"); pg.fill("main input[name=email]", "trener@test.local")
            pg.fill("main input[name=password]", "lozinka123"); pg.click("main button[type=submit]")
            pg.wait_for_load_state("networkidle")
            pg.goto(server + "/clanarine"); pg.wait_for_load_state("networkidle")
            f = pg.locator(form)
            shows = lambda: tuple(f.locator(f'select[name="{name}"]').is_visible() for name in ("sessions", "tier"))
            seen.append((js, "load", shows()))
            for plan in ("online", "grupni", "individualni", "online", "prehrana"):
                f.locator('select[name="plan"]').select_option(plan)
                seen.append((js, plan, shows()))
            ctx.close()
        browser.close()
    # (sessions shown, tier shown) after each choice
    script = [("load", (True, False)), ("online", (False, True)), ("grupni", (True, False)),
              ("individualni", (False, False)), ("online", (False, True)), ("prehrana", (False, False))]
    plain = [(step, (True, True)) for step, _ in script]
    assert seen == [(True, *s) for s in script] + [(False, *s) for s in plain], seen
    assert not errs, errs


def test_an_amount_without_a_number_prints_without_the_euro_sign():
    """"na upit" is a price the owner may type; "na upit €" is not. A number
    keeps its sign: "50 €"."""
    make_user("ivan@test.local", plans=("grupni",)); make_user("trener@test.local", is_trainer=True)
    gym_examples()                                                          # Individualno's line prints it on the landing
    db.set_copy("price.rehabilitacija.amount", "na upit", None)
    landing = TestClient(app).get("/").text
    mine = client_for("ivan@test.local").get("/cjenik").text
    for page in (landing, mine):
        assert "na upit</span>" in page                                      # printed
        assert "na upit</span> €" not in page and "na upit</span>&nbsp;€" not in page   # bare
    assert "Bazna cijena" not in card_on(mine, "rehabilitacija")             # and no base under it
    assert "50</span> €</b>" in landing                                     # a number keeps its €
    assert "50</span> € <small>" in mine
    # an amount typed with its own sign gets no second one (21.10.2026: a
    # gym card's yearly price, typed so where the landing added none, is its
    # plan's slot since migration 6e2b9d41c7a3): individualni's, on
    # Individualno's card, and a price on Cjenik
    db.set_copy("price.individualni.year_amount", "1.200 €", None)
    db.set_copy("price.reformer.amount", "1.300 €", None)
    for page, said in ((TestClient(app).get("/").text, "1.200 €"), (client_for("ivan@test.local").get("/cjenik").text, "1.300 €")):
        assert f"{said}</span>" in page and f"{said}</span> €" not in page


# ---------- the bazna cijena (23.11.2026) ----------
#
# Croatia's Pravilnik o isticanju bazne cijene proizvoda (NN 132/2026, in
# force since 17.11.2026): beside each retail price its bazna cijena, for a
# service the price applied on 10.9.2026. Every price slot has a base slot
# (copy.BASE_OF), a gym card's own prices two columns (GYM_CARD_BASE_OF);
# "Bazna cijena na 10.9.2026.: 50 €" prints under a price that holds a number, inside its
# .price block, for a visitor only when the base holds a number too.

def test_a_visitor_sees_the_bazna_cijena_under_every_price_that_is_a_number():
    """On the landing a guest reads "Bazna cijena na 10.9.2026.: <base> €" under every
    price that holds a number, in the same .price block (the Mjesečno /
    Godišnje switch shows it with its price): START's monthly "50 €",
    Dvorana's and Individualno's plans' monthly prices, a gym card's own
    typed price (as typed, its base with " €" after a number); under "na
    upit" nothing (every tier's yearly, PRO's and ELITE's monthly, the gym
    plans' yearly, a new card's yearly). Individualno's line of its other
    plans says each one's base in brackets, "(Bazna cijena na 10.9.2026.: 25 €)". A base
    that is no number is the editor's box alone: a guest never gets
    "Bazna cijena na 10.9.2026.:" with nothing after it."""
    make_user("trener@test.local", is_trainer=True)
    gym_examples()
    own = db.add_gym_card(None).id                                           # the editor's card: its own price
    for column, text in (("price", "40"), ("unit", "/ mjesečno"), ("base_price", "40")):
        db.set_gym_card_field(own, column, text, None)
    landing = TestClient(app).get("/").text
    start, pro, elite = (prices(card) for card in tier_cards(landing))
    assert start == [("month", "50 € / mjesečno", "Bazna cijena na 1.12.2026.: 50 €"), ("year", "na upit", None)]   # QMove's day
    assert pro == elite == [("month", "na upit", None), ("year", "na upit", None)]
    dvorana, individualno, third = landing.split('id="dvorana"')[1].split('class="card offer')[1:4]
    assert prices(dvorana) == [("month", "60–80 € / paket", "Bazna cijena na 10.9.2026.: 60 / 70 / 80 €"), ("year", "na upit", None)]
    assert prices(individualno) == [("month", "35 € / trening", "Bazna cijena na 10.9.2026.: 35 €"), ("year", "na upit", None)]
    assert prices(third) == [("month", "40 / mjesečno", "Bazna cijena na 10.9.2026.: 40 €"), ("year", "na upit", None)]
    assert read(individualno.split('<p class="price-note">')[1].split("</p>")[0]) == (
        "u dvoje ili troje 25 € / trening (Bazna cijena na 10.9.2026.: 25 €) · kineziterapija 50 € / terapija (Bazna cijena na 10.9.2026.: 50 €)")
    db.set_copy("price.individualni.base", "na upit", None)                   # a base that is no number
    db.set_copy("price.poluindividualni.base", "na upit", None)
    individualno = TestClient(app).get("/").text.split('id="dvorana"')[1].split('class="card offer')[2]
    assert prices(individualno)[0] == ("month", "35 € / trening", None)
    assert read(individualno.split('<p class="price-note">')[1].split("</p>")[0]) == (
        "u dvoje ili troje 25 € / trening · kineziterapija 50 € / terapija (Bazna cijena na 10.9.2026.: 50 €)")
    individualno = client_for("trener@test.local").get("/").text.split('id="dvorana"')[1].split('class="card offer')[2]
    assert prices(individualno)[0] == ("month", "35 € / trening", "Bazna cijena na 10.9.2026.: na upit")   # the editor's box
    assert 'data-copy="price.individualni.base"' in individualno and 'data-copy="price.base_label"' in individualno


def test_moja_clanarina_and_cjenik_print_the_bazna_cijena_under_their_prices():
    """/moja-clanarina's prices carry their base too, a plan held's Cijena
    fact, and Cjenik's, a visitor's as a member's: its lines' and the QMove
    tiers' (none under "na upit"; every card of it: tests/test_cjenik.py).
    Prehrana's MojiMakrosi line under the Cijena fact of a member's own has
    each add-on amount with its base in brackets ("3 € uz dvoranu (Bazna
    cijena na 10.9.2026.: 3 €), …"). A price typed with its own sign gets
    no second one, nor does its base. A base never says "od", and the
    group's is its three pakets' own (1.12.2026)."""
    make_user("ivan@test.local", plans=("grupni", "prehrana")); make_user("ana@test.local", plans=("grupni",))
    page = client_for("ivan@test.local").get("/moja-clanarina").text
    fact = '<dt><span class="t">Cijena</span></dt>'                              # its caption, a slot (25.11.2026)
    held = card_on(page, "grupni").split(fact)[1].split("</dd>")[0]
    assert prices(held) == [("", "60–80 € / paket", "Bazna cijena na 10.9.2026.: 60 / 70 / 80 €")]
    held = card_on(page, "prehrana").split(fact)[1].split("</dd>")[0]
    assert prices(held) == [("", "3 € / mjesečno", "Bazna cijena na 10.9.2026.: 3 €")]
    hint = "3 € uz dvoranu (Bazna cijena na 10.9.2026.: 3 €), 5 € uz online (Bazna cijena na 10.9.2026.: 5 €)"
    assert read(held.split('class="hint price-hint">')[1].split("</div>")[0]) == hint
    page = TestClient(app).get("/cjenik").text
    assert prices(card_on(page, "individualni")) == [("", "35 € / trening", "Bazna cijena na 10.9.2026.: 35 €")]
    assert prices(card_on(page, "online")) == [("month", "50 € / mjesečno", "Bazna cijena na 1.12.2026.: 50 €"),
                                               ("year", "na upit", None)]
    assert prices(card_on(page, "online-pro")) == [("month", "na upit", None), ("year", "na upit", None)]
    db.set_copy("offer.online2.year_price", "400 €", None); db.set_copy("offer.online2.year_base", "380 €", None)
    pro = card_on(client_for("ivan@test.local").get("/cjenik").text, "online-pro")
    assert prices(pro)[1] == ("year", "400 €", "Bazna cijena na 1.12.2026.: 380 €")


def test_a_prices_first_number_is_its_bazna_cijena_too():
    """The first number saved into a price whose base holds none
    (price.grupni.year_amount, "na upit" both) is its base too, the same
    text stored, and the answer says so ("also": the editor redraws it);
    the next number leaves the base as it is, Zadano on the price never
    touches it, and a price that is no number fills nothing. A price whose
    base holds a number from the start (an amount's) leaves it alone. The
    same for a gym card's own price and yearly price, on its row's base
    columns; its unit is no price. The words before every base,
    price.base_label, are a number's slot: emptied, "Bazna cijena na 10.9.2026." comes
    back."""
    make_user("trener@test.local", is_trainer=True)
    t = client_for("trener@test.local")

    def save(key: str, **data) -> dict:
        return t.post(f"/copy/{key}", data=data).json()

    assert save("price.grupni.year_amount", text="500") == {
        "ok": True, "text": "500", "default": False, "also": [{"key": "price.grupni.year_base", "text": "500"}]}
    assert db.copy_texts()["price.grupni.year_base"] == "500"
    assert save("price.grupni.year_amount", text="550") == {"ok": True, "text": "550", "default": False}
    assert save("price.grupni.year_amount", reset="1") == {"ok": True, "text": "na upit", "default": True}
    texts = db.copy_texts()
    assert "price.grupni.year_amount" not in texts and texts["price.grupni.year_base"] == "500"
    assert save("price.rehabilitacija.year_amount", text="po dogovoru") == {"ok": True, "text": "po dogovoru", "default": False}
    assert save("price.grupni.amount", text="70") == {"ok": True, "text": "70", "default": False}
    assert not {"price.rehabilitacija.year_base", "price.grupni.base"} & set(db.copy_texts())   # left alone

    card = db.add_gym_card(None).id                                          # "na upit", no base
    assert save(f"dvorana.{card}.price", text="40") == {
        "ok": True, "text": "40", "default": False, "also": [{"key": f"dvorana.{card}.base_price", "text": "40"}]}
    assert save(f"dvorana.{card}.price", text="45") == {"ok": True, "text": "45", "default": False}
    assert save(f"dvorana.{card}.price", reset="1") == {"ok": True, "text": "na upit", "default": True}
    assert save(f"dvorana.{card}.year_price", text="400 €")["also"] == [{"key": f"dvorana.{card}.base_year_price", "text": "400 €"}]
    assert save(f"dvorana.{card}.unit", text="/ 10 dolazaka") == {"ok": True, "text": "/ 10 dolazaka", "default": False}
    g = db.gym_card(card)
    assert (g.price, g.base_price, g.year_price, g.base_year_price) == ("na upit", "40", "400 €", "400 €")

    assert save("price.base_label", text="") == {"ok": True, "text": "Bazna cijena na 10.9.2026.", "default": True}
    assert "price.base_label" not in db.copy_texts()


def test_the_migration_starts_every_typed_price_as_its_own_base_and_back():
    """8a67c43d0bb4, run for real on qmt_test as a database from before it
    is (the gym cards without their two base columns): every card's
    base_price and base_year_price take its price and year_price; every
    price slot the gym owner typed gets a row for its base, the same text
    (who and when: none and now), unless the base has a row already; a
    price nobody typed gets none (its base's default is the price's own).
    Its own copy of BASE_OF agrees with copy's, and both pages read what it
    wrote. Downgrade drops the columns and every base's row, the label's
    too, and leaves the rest."""
    mig = _migration("8a67c43d0bb4_bazna_cijena.py")
    assert (mig.revision, mig.down_revision) == ("8a67c43d0bb4", "45c543c860f3")
    since = {p: b for p, b in copy.BASE_OF.items()                          # the reformer's (30.11.2026) and
             if p.startswith(("price.reformer.", "cjenik.grupni"))}         # the pakets' on Cjenik (1.12.2026)
    assert mig.BASE_OF == {p: b for p, b in copy.BASE_OF.items() if p not in since} and mig.LABEL in copy.SLOTS
    assert since == {"price.reformer.amount": "price.reformer.base", "price.reformer.year_amount": "price.reformer.year_base",
                     **{f"cjenik.grupni{n}.price": f"cjenik.grupni{n}.base" for n in (8, 12, 16)}}
    for price, base in copy.BASE_OF.items():                                 # a base starts as its price, without "od" …
        assert copy.SLOTS[base].required, base
        if base != "price.grupni.base":                                      # … and the group's as its pakets' three
            assert copy.SLOTS[base].default == copy.as_base(copy.SLOTS[price].default), base
    assert copy.SLOTS["price.grupni.base"].default == "60 / 70 / 80"
    uid = make_user("trener@test.local", is_trainer=True)
    gym_examples()
    own = db.add_gym_card(None).id
    for column, text in (("price", "40"), ("year_price", "400 €")):
        db.set_gym_card_field(own, column, text, uid)
    typed = {"price.individualni.amount": "38", "offer.online2.price": "29 €", "addon.dvorana": "4",
             "offer.online3.price": "49 €", "hero.kicker": "Ostaje kakav jest."}
    for key, text in {**typed, "offer.online3.base": "45 €"}.items():       # a base typed already: kept
        db.set_copy(key, text, uid)
    with db.engine.begin() as conn:
        conn.execute(sa_text("ALTER TABLE gym_cards DROP COLUMN base_price, DROP COLUMN base_year_price"))

    def run(step) -> None:
        with db.engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
            step()

    run(mig.upgrade)
    with db.engine.begin() as conn:
        rows = [tuple(r) for r in conn.execute(sa_text(
            "SELECT price, year_price, base_price, base_year_price FROM gym_cards ORDER BY position"))]
    assert rows == [("", "na upit", "", "na upit")] * 2 + [("40", "400 €", "40", "400 €")]
    bases = {k: v for k, v in db.copy_texts().items() if k in copy.BASE_OF.values()}
    assert bases == {"price.individualni.base": "38", "offer.online2.base": "29 €", "addon.dvorana.base": "4",
                     "offer.online3.base": "45 €"}
    with db.session_scope() as s:
        row = s.get(SiteCopy, "price.individualni.base")
        assert row.updated_by is None and row.updated_at is not None
    individualno = TestClient(app).get("/").text.split('id="dvorana"')[1].split('class="card offer')[2]
    assert prices(individualno)[0] == ("month", "38 € / trening", "Bazna cijena na 10.9.2026.: 38 €")
    pro = card_on(client_for("trener@test.local").get("/cjenik").text, "online-pro")
    assert prices(pro)[0] == ("month", "29 €", "Bazna cijena na 1.12.2026.: 29 €")

    db.set_copy("price.base_label", "Bazna cijena na dan 10.9.2026.", uid)
    run(mig.downgrade)
    assert not {"base_price", "base_year_price"} & {c["name"] for c in sa_inspect(db.engine).get_columns("gym_cards")}
    assert db.copy_texts() == typed
