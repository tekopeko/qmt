"""Push notifications (30.11.2026): the owner's "app push notifications".

A member switches them on in his profile, in each browser by itself; they
come at the emails' hours and beside the emails. What can go wrong quietly is
asked here: the encryption against RFC 8291's own worked example (a phone
drops a message it cannot read, with no error anyone sees), the addresses the
server may post to, whose phone gets whose reminders, and each reminder once.
No request leaves the suite (conftest; `service` below stands in for the push
services).
"""

from __future__ import annotations

import importlib.util
import json
import os
import pathlib
import re
import subprocess
import threading
import time
from datetime import date, datetime, timedelta
from urllib.parse import unquote

os.environ["DATABASE_URL"] = "postgresql+psycopg:///qmt_test"
os.environ["ALLOWED_EMAILS"] = "ivan@test.local,ana@test.local"
os.environ["OWNER_EMAIL"] = "trener@test.local"

import httpx
import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from fastapi.testclient import TestClient
from sqlalchemy import func, inspect as sa_inspect, select, text as sa_text

from qmt import auth, config, db, mailer, push, reminders
from qmt.models import Base, Message, PushDevice, PushKeys, ReminderLog, User
from qmt.web.app import app

# RFC 8291, section 5 and appendix A
UA_PUBLIC = "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"
UA_PRIVATE = "q1dXpw3UpT5VOmu_cf_v6ih07Aems3njxI-JWgLcM94"
SECRET = "BTBZMqHH6r4Tts7J_aSIgg"
AS_PRIVATE = "yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"
AS_PUBLIC = "BP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A8"
SALT, CEK, NONCE = "DGv6ra1nlYgDCS1FRnbzlw", "oIhVW04MRdy2XN9CiKLxTg", "4h_95klXJ5E_qnoN"
PLAIN = b"When I grow up, I want to be a watermelon"
BODY = ("DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK"
        "6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")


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


def address(n: int = 1) -> str:
    return f"https://fcm.googleapis.com/fcm/send/device-{n}"


def browser(n: int = 1) -> dict[str, str]:
    """What the browser of device `n` sends (the RFC example's keys)."""
    return {"endpoint": address(n), "p256dh": UA_PUBLIC, "auth_key": SECRET}


def opened(body: bytes) -> bytes:
    """A message as the browser reads it, with its own private key: RFC
    8291's receiving side, written here from the RFC and not from push.py."""
    salt, size, their = body[:16], int.from_bytes(body[16:20], "big"), body[21:21 + body[20]]
    assert size == 4096 and len(their) == 65

    def derive(salt_: bytes, key: bytes, info: bytes, n: int) -> bytes:
        return HKDF(algorithm=hashes.SHA256(), length=n, salt=salt_, info=info).derive(key)

    mine = ec.derive_private_key(int.from_bytes(push.unb64(UA_PRIVATE), "big"), ec.SECP256R1())
    shared = mine.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), their))
    key = derive(push.unb64(SECRET), shared, b"WebPush: info\0" + push.unb64(UA_PUBLIC) + their, 32)
    cek, nonce = (derive(salt, key, b"Content-Encoding: " + what, n) for what, n in ((b"aes128gcm\0", 16), (b"nonce\0", 12)))
    if salt == push.unb64(SALT):
        assert (cek, nonce) == (push.unb64(CEK), push.unb64(NONCE))     # the RFC's own intermediate values
    text = AESGCM(cek).decrypt(nonce, body[86:], None)
    assert text[-1:] == b"\x02"                                         # the last record
    return text[:-1]


@pytest.fixture
def service(monkeypatch):
    """The push services: what was posted, and how each address answers."""
    got = {"posts": [], "answers": {}}

    def post(url, body, headers):
        got["posts"].append((url, json.loads(opened(body)), headers))
        answer = got["answers"].get(url, 201)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(push, "_post", post)
    return got


@pytest.fixture
def mails(monkeypatch):
    sent: list[tuple] = []
    monkeypatch.setattr(config, "email_enabled", lambda: True)
    monkeypatch.setattr(mailer, "_send", lambda to, subject, html, text=None: sent.append((to, subject)) or True)
    return sent


# ---------- the encryption and the signature ----------

def test_a_message_is_encrypted_as_rfc_8291_s_example():
    body = push.encrypt(PLAIN, UA_PUBLIC, SECRET, salt=push.unb64(SALT), own=AS_PRIVATE)
    assert push.b64(body) == BODY and body[21:86] == push.unb64(AS_PUBLIC)
    assert opened(body) == PLAIN
    # every message its own salt and key pair, and each opens
    a, b = (push.encrypt("Sutra imaš trening č".encode(), UA_PUBLIC, SECRET) for _ in range(2))
    assert a[:16] != b[:16] and a[21:86] != b[21:86] and opened(a) == opened(b) == "Sutra imaš trening č".encode()
    assert len(push.encrypt(b"x" * push.PAYLOAD_MAX, UA_PUBLIC, SECRET)) <= 4096
    with pytest.raises(ValueError):
        push.encrypt(b"x" * (push.PAYLOAD_MAX + 1), UA_PUBLIC, SECRET)


def test_a_request_is_signed_for_its_push_service_alone():
    keys = push.new_keys()
    assert len(push.unb64(keys.private)) == 32 and len(push.unb64(keys.public)) == 65 and keys != push.new_keys()
    header = push.signature("https://web.push.apple.com/abc?x=1", keys, "https://qmt.example", now=1_800_000_000)
    token, key = re.fullmatch(r"vapid t=([^,]+), k=(\S+)", header).groups()
    head, claims, signed = token.split(".")
    assert key == keys.public and json.loads(push.unb64(head)) == {"typ": "JWT", "alg": "ES256"}
    assert json.loads(push.unb64(claims)) == {
        "aud": "https://web.push.apple.com", "exp": 1_800_000_000 + 12 * 3600, "sub": "https://qmt.example"}
    raw = push.unb64(signed)
    assert len(raw) == 64                                               # r and s, not DER
    public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), push.unb64(keys.public))
    public.verify(encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")),
                  f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))


# ---------- where the server may post ----------

def test_only_the_browser_makers_addresses_are_taken():
    """The address comes from the browser of anyone logged in, and the
    server posts to it: nothing but a known push service, ever."""
    for good in ("https://fcm.googleapis.com/fcm/send/a:b-c_d", "https://fcm.googleapis.com/wp/abc",
                 "https://updates.push.services.mozilla.com/wpush/v2/gAAA", "https://web.push.apple.com/QAbc",
                 "https://db5p.notify.windows.com/w/?token=BQY%3d"):
        assert push.allowed(good), good
    for bad in ("", "http://fcm.googleapis.com/x", "https://example.com/x", "https://localhost/x", "https://127.0.0.1/x",
                "https://169.254.169.254/latest/meta-data", "https://[::1]/x", "https://db/x", "ftp://fcm.googleapis.com/x",
                "https://fcm.googleapis.com.evil.com/x", "https://evilfcm.googleapis.com/x", "https://xpush.apple.com/x",
                "https://push.apple.com/x", "https://.push.apple.com/x", "https://evil.com/.push.apple.com",
                "https://evil.com#.push.apple.com", "https://evil.com?.push.apple.com",
                "https://user@fcm.googleapis.com/x", "https://fcm.googleapis.com@evil.com/x",
                "https://fcm.googleapis.com:8080/x", "https://fcm.googleapis.com:443/x", "https://fcm.googleapis.com:x/y",
                "https://evil.com\\@fcm.googleapis.com/x", "https://fcm.googleapis.com\\.evil.com/x",
                "https://fcm.googleapis.com/x y", "https://fcm.googleapis.com/x\n", "https://fcm.googleapis.com/č",
                " https://fcm.googleapis.com/x", "//fcm.googleapis.com/x",
                "https://fcm.googleapis.com/" + "a" * push.ENDPOINT_MAX):
        assert not push.allowed(bad), bad


def test_a_stored_address_is_checked_again_and_a_redirect_is_not_followed(monkeypatch):
    """Whatever got into the table, the server posts nowhere else."""
    posted = []
    monkeypatch.setattr(push, "_post", lambda *a: posted.append(a) or 201)
    keys = push.new_keys()
    device = PushDevice(endpoint="https://127.0.0.1/x", p256dh=UA_PUBLIC, secret=SECRET)
    assert push.send(device, {"title": "x"}, 60, keys, "https://qmt.example") == "failed" and posted == []
    monkeypatch.undo()
    made = {}

    class Client:
        def __init__(self, **kw): made.update(kw)
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def post(self, url, **kw): return httpx.Response(307, headers={"location": "https://127.0.0.1/"})

    monkeypatch.setattr(httpx, "Client", Client)
    device.endpoint = address()
    assert push.send(device, {"title": "x"}, 60, keys, "https://qmt.example") == "failed"
    assert made["follow_redirects"] is False and made["timeout"] == push.TIMEOUT


def test_a_log_line_never_names_a_device_s_address(monkeypatch, capsys):
    keys = push.new_keys()
    device = PushDevice(endpoint=address(77), p256dh=UA_PUBLIC, secret=SECRET)
    for answer in (500, 403, RuntimeError(address(77))):
        def post(*_, answer=answer):
            if isinstance(answer, Exception):
                raise answer
            return answer

        monkeypatch.setattr(push, "_post", post)
        assert push.send(device, {"title": "x"}, 60, keys, "https://qmt.example") == "failed"
    out = capsys.readouterr().out
    assert out.count("[push] fcm.googleapis.com: ") == 3 and "device-77" not in out


# ---------- switching them on and off ----------

def test_a_member_switches_them_on_tries_them_and_switches_them_off(service):
    uid = make_user("ivan@test.local")
    c = client_for("ivan@test.local")
    page = c.get("/profil").text
    key = re.search(r'id="push"[^>]*data-key="([^"]+)"', page).group(1)
    assert key == db.push_keys().public == re.search(r'data-key="([^"]+)"', c.get("/profil").text).group(1)   # kept
    r = c.post("/profil/obavijesti/stanje", data={"endpoint": address()})
    assert r.json() == {"ok": True, "on": False} and r.headers["cache-control"] == "private, no-store"
    assert c.post("/profil/obavijesti", data=browser()).json() == {"ok": True, "on": True}
    assert c.post("/profil/obavijesti/stanje", data={"endpoint": address()}).json()["on"] is True
    assert c.post("/profil/obavijesti", data=browser()).status_code == 200          # again: still one
    assert [d.endpoint for d in db.push_devices()[uid]] == [address()]

    assert c.post("/profil/obavijesti/proba", data={"endpoint": address()}).json() == {"ok": True, "on": True}
    (url, message, headers), = service["posts"]
    assert url == address() and message["title"] == "Obavijesti su uključene" and message["url"] == "/profil"
    assert headers["Content-Encoding"] == "aes128gcm" and headers["TTL"] == str(reminders.TTL_TEST)
    assert headers["Authorization"].endswith(f", k={key}")
    # at most one in ten seconds
    assert c.post("/profil/obavijesti/proba", data={"endpoint": address()}).status_code == 429
    assert len(service["posts"]) == 1

    assert c.post("/profil/obavijesti/iskljuci", data={"endpoint": address()}).json() == {"ok": True, "on": False}
    assert db.push_devices() == {}
    assert c.post("/profil/obavijesti/proba", data={"endpoint": address()}).json() == {"ok": False, "on": False}


def test_a_trial_to_a_device_its_service_no_longer_knows_switches_it_off(service):
    uid = make_user("ivan@test.local")
    c = client_for("ivan@test.local")
    c.post("/profil/obavijesti", data=browser())
    service["answers"][address()] = 500
    assert c.post("/profil/obavijesti/proba", data={"endpoint": address()}).json() == {"ok": False, "on": True}
    with db.session_scope() as s:
        s.scalar(select(PushDevice)).tested_at = datetime.now(config.TZ) - timedelta(minutes=1)
    service["answers"][address()] = 410
    assert c.post("/profil/obavijesti/proba", data={"endpoint": address()}).json() == {"ok": False, "on": False}
    assert uid not in db.push_devices()


def test_what_is_no_browser_s_subscription_is_refused():
    make_user("ivan@test.local")
    c = client_for("ivan@test.local")
    off_curve = push.b64(b"\x04" + b"\x01" * 64)
    for bad in ({"endpoint": "https://example.com/x"}, {"endpoint": "http://127.0.0.1:8100/admin"}, {"p256dh": "x"},
                {"p256dh": off_curve}, {"p256dh": UA_PUBLIC[:-4]}, {"p256dh": "BC/+="}, {"auth_key": "AAAA"},
                {"auth_key": UA_PUBLIC}, {"auth_key": "č"}):
        assert c.post("/profil/obavijesti", data={**browser(), **bad}).status_code == 400, bad
    assert db.push_devices() == {}


def test_one_member_never_touches_another_s_device_and_a_browser_is_one_member_s(service):
    """A shared phone: whoever switches them on there last has it, and
    nobody switches off, tries or asks about another's."""
    ivan, ana = make_user("ivan@test.local"), make_user("ana@test.local")
    i, a = client_for("ivan@test.local"), client_for("ana@test.local")
    i.post("/profil/obavijesti", data=browser())
    assert a.post("/profil/obavijesti/stanje", data={"endpoint": address()}).json()["on"] is False
    assert a.post("/profil/obavijesti/proba", data={"endpoint": address()}).json() == {"ok": False, "on": False}
    a.post("/profil/obavijesti/iskljuci", data={"endpoint": address()})
    a.post("/logout", data={"uredaj": address()})
    assert list(db.push_devices()) == [ivan] and service["posts"] == []
    a = client_for("ana@test.local")
    assert a.post("/profil/obavijesti", data=browser()).json()["on"] is True
    assert list(db.push_devices()) == [ana]
    assert i.post("/profil/obavijesti/stanje", data={"endpoint": address()}).json()["on"] is False


STAFF_LEAD = "Na ovom uređaju, kad član pošalje poruku u radnom vremenu. Svaki uređaj uključuješ posebno."


def test_staff_have_the_card_on_their_profile_and_cannot_switch_a_member_s_on_for_themselves():
    """While staff act as a member, the browser is theirs: his reminders
    would come to their phone. Since 5.12.2026 a staff account switches its
    own on (Poruke → Postavke, the same routes: a member's message in the
    chat's working hours, tests/test_poruke.py), and since 16.12.2026 on its
    own profile too (the owner: "It should be the same for me and for the
    users, I want to have that option as well"): the member's card with the
    app's key, its lead staff's words; a member's keeps his."""
    make_user("trener@test.local", is_trainer=True)
    uid = make_user("ivan@test.local")
    c = client_for("trener@test.local")
    own = c.get("/profil").text
    card = own.split('id="push"', 1)[1].split("</section>", 1)[0]
    assert f'data-key="{db.push_keys().public}"' in card and STAFF_LEAD in card and 'data-do="on"' in card
    assert 'data-do="test"' in card and "disabled" not in card and "Podsjetnici ti stižu emailom" not in card
    members = client_for("ivan@test.local").get("/profil").text
    assert 'id="push"' in members and STAFF_LEAD not in members
    paths = ("", "/stanje", "/iskljuci", "/proba")
    for path in paths:
        assert TestClient(app).post(f"/profil/obavijesti{path}", data=browser()).status_code == 401
    assert c.post("/profil/obavijesti/stanje", data={"endpoint": address()}).json() == {"ok": True, "on": False}
    assert c.post(f"/kao/{uid}", follow_redirects=False).status_code == 303
    page = c.get("/profil")
    # (5.12.2026) his card as a preview: shown, its button disabled, no key, a line saying why
    assert page.status_code == 200 and 'id="push"' in page.text and "data-key" not in page.text
    assert '<button type="button" class="btn btn-sm" disabled>' in page.text and "Pregled: obavijesti član uključuje sam" in page.text
    assert 'id="pushCard"' not in c.get("/").text                     # nor the reminder: the browser is theirs
    for path in (*paths, "/kljuc"):
        r = c.post(f"/profil/obavijesti{path}?kao={uid}", data={**browser(), "kao": str(uid)},
                   headers={"X-QMT-Kao": str(uid)}, follow_redirects=False)
        assert r.status_code in (303, 403, 409), path
    assert db.push_devices() == {}


def test_the_reminder_card_is_a_member_s_on_his_pages_but_the_profile():
    """The notifications reminder (5.12.2026): drawn (hidden, for its
    script) on a member's pages but the profile (whose card it shortens)
    and a one-task page; never for a guest or a staff account, nor while
    staff act as a member. Its "Uključi" takes the app's key from
    …/kljuc, the account's own (a guest: 401)."""
    make_user("trener@test.local", is_trainer=True)
    make_user("ivan@test.local", plans=("grupni", "online"))
    ci, t = client_for("ivan@test.local"), client_for("trener@test.local")
    for path in ("/", "/raspored", "/karton", "/moja-clanarina", "/cjenik", "/poruke"):
        page = ci.get(path).text
        assert page.count('id="pushCard"') == 1 and 'id="pushCardGo"' in page, path
    assert 'id="pushCard"' not in ci.get("/profil").text and 'id="pushCard"' not in ci.get("/upitnik").text
    for c, paths in ((TestClient(app), ("/", "/cjenik")), (t, ("/", "/raspored"))):
        for path in paths:
            assert 'id="pushCard"' not in c.get(path).text, path
    page = ci.get("/").text
    assert 'data-done="✓ Obavijesti su uključene na ovom uređaju."' in page and "Uključi obavijesti" in page
    assert ci.post("/profil/obavijesti/kljuc").json() == {"ok": True, "key": db.push_keys().public}
    assert TestClient(app).post("/profil/obavijesti/kljuc").status_code == 401


def test_logging_out_and_a_new_password_switch_them_off():
    ivan = make_user("ivan@test.local")
    c, other = client_for("ivan@test.local"), client_for("ivan@test.local")
    c.post("/profil/obavijesti", data=browser(1)); other.post("/profil/obavijesti", data=browser(2))
    assert 'name="uredaj" value=""' in c.get("/profil").text             # the script fills it in
    c.post("/logout", data={"uredaj": address(1)})
    assert [d.endpoint for d in db.push_devices()[ivan]] == [address(2)]    # his other phone keeps its
    other.post("/logout")                                                # a browser without any
    assert len(db.push_devices()[ivan]) == 1
    token = auth.make_reset_token("ivan@test.local", db.get_user(ivan).password_hash)
    r = TestClient(app).post("/reset", data={"token": token, "password": "nova-lozinka-9"}, follow_redirects=False)
    assert "/login" in r.headers["location"] and db.push_devices() == {}


def test_a_member_has_ten_devices_the_newest_and_they_go_with_his_account():
    ivan = make_user("ivan@test.local")
    ana = make_user("ana@test.local")
    db.add_push_device(ana, address(100), UA_PUBLIC, SECRET)
    for n in range(db.PUSH_DEVICES_MAX + 2):
        db.add_push_device(ivan, address(n), UA_PUBLIC, SECRET)
    have = {d.endpoint for d in db.push_devices()[ivan]}
    assert have == {address(n) for n in range(2, db.PUSH_DEVICES_MAX + 2)} and len(db.push_devices()[ana]) == 1
    with db.session_scope() as s:
        s.delete(s.get(User, ivan))
    assert list(db.push_devices()) == [ana]


def test_first_askers_at_once_get_one_key_pair_and_devices_at_once_stay_ten():
    ivan = make_user("ivan@test.local")
    gate, keys, failed = threading.Barrier(6), [], []

    def ask(n: int) -> None:
        try:
            gate.wait()
            keys.append(db.push_keys())
            for k in range(3):
                db.add_push_device(ivan, address(n * 3 + k), UA_PUBLIC, SECRET)
        except Exception as e:                           # noqa: BLE001
            failed.append(e)

    threads = [threading.Thread(target=ask, args=(n,)) for n in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert failed == [] and len(set(keys)) == 1 and len(keys) == 6
    with db.session_scope() as s:
        assert len(s.scalars(select(PushKeys)).all()) == 1
    assert len(db.push_devices()[ivan]) == db.PUSH_DEVICES_MAX


def test_a_device_switched_on_anew_is_not_forgotten_for_its_old_self():
    """Its push service answered "gone" for what was read before."""
    ivan = make_user("ivan@test.local")
    db.add_push_device(ivan, address(), UA_PUBLIC, SECRET)
    old = db.push_devices()[ivan]
    db.add_push_device(ivan, address(), UA_PUBLIC, push.b64(b"n" * 16))
    db.forget_push_devices(old)
    assert db.push_devices()[ivan][0].secret == push.b64(b"n" * 16)
    db.forget_push_devices(db.push_devices()[ivan])
    assert db.push_devices() == {}


# ---------- the reminders ----------

def at(hour: int) -> datetime:
    return datetime.now(config.TZ).replace(hour=hour, minute=5, second=0, microsecond=0)


def booked_tomorrow(uid: int, hour: int, title: str = "Grupni trening") -> int:
    day = config.today() + timedelta(days=1)
    sid = db.add_oneoff_session(title, datetime(day.year, day.month, day.day, hour, tzinfo=config.TZ), 60, 8, None)
    db.book(uid, sid)
    return sid


def due_soon(uid: int, plan: str) -> None:
    from qmt.models import Membership
    with db.session_scope() as s:
        m = s.scalar(select(Membership).where(Membership.user_id == uid, Membership.plan == plan))
        m.next_payment = config.today() - timedelta(days=Membership.GRACE_DAYS - 2)


def test_the_two_reminders_come_at_their_hours_once_and_in_place_of_the_emails(service, mails):
    """5.12.2026 (the owner's yes to "a member with notifications on gets
    only the notification"): ivan, with two devices, is notified and not
    mailed; ana, with none, mailed (tomorrow's termin email switched on)."""
    ivan, ana = make_user("ivan@test.local", plans=("grupni",)), make_user("ana@test.local", plans=("grupni",))
    for n in (1, 2):
        db.add_push_device(ivan, address(n), UA_PUBLIC, SECRET)          # two devices; ana has none
    booked_tomorrow(ivan, 9); booked_tomorrow(ivan, 18, "Trening <b>&"); booked_tomorrow(ana, 9)
    due_soon(ivan, "grupni")
    settings(termin_email_on=True)
    for hour in (3, 7, 21, 23):
        assert not any(reminders.run_once(at(hour)).values())            # nothing at night
    assert reminders.run_once(at(10)) == {"clanarina": 0, "termin": 0, "push": 1, "failed": 0}
    due = {m.plan: m for m in db.memberships_for(ivan)}["grupni"].dospijece
    assert [url for url, *_ in service["posts"]] == [address(1), address(2)]
    for _, message, headers in service["posts"]:
        # the member's words for the three dates (15.12.2026): the last day to pay, dospijeće, "najkasnije do"
        assert message == {"title": "Uplata članarine", "body": f"Grupni trening: uplati najkasnije do {due:%-d.%-m.%Y.}",
                           "url": "/uplata/grupni", "tag": "clanarina-grupni"}
        assert headers["TTL"] == str(reminders.TTL_MEMBERSHIP)
    service["posts"].clear()
    assert reminders.run_once(at(17)) == {"clanarina": 0, "termin": 1, "push": 1, "failed": 0}
    day = config.today() + timedelta(days=1)
    from qmt.models import WEEKDAYS_SHORT
    when = f"{WEEKDAYS_SHORT[day.weekday()]} {day:%-d.%-m.}"
    message = service["posts"][0][1]
    assert message == {"title": "Sutra imaš trening", "url": "/raspored", "tag": "termin",
                       "body": f"Grupni trening, {when} 09:00\nTrening <b>&, {when} 18:00"}     # plain text: no HTML
    assert len(service["posts"]) == 2 and [to for to, _ in mails] == ["ana@test.local"]
    service["posts"].clear()
    for hour in (17, 18, 20):
        assert not any(reminders.run_once(at(hour)).values())
    assert service["posts"] == [] and len(mails) == 1


def test_a_reminder_goes_one_way_and_a_device_that_fails_gets_it_again_or_its_email(service, monkeypatch, mails):
    """Told by email, a member who switches notifications on after it is
    not told again; a later booking is his notification alone. One that no
    device took is tried again by the next pass (without email configured
    too); a device its service no longer knows is forgotten, and the next
    pass mails him."""
    ivan = make_user("ivan@test.local", plans=("grupni",))
    settings(termin_email_on=True)
    booked_tomorrow(ivan, 9)
    assert reminders.run_once(at(17)) == {"clanarina": 0, "termin": 1, "push": 0, "failed": 0}
    db.add_push_device(ivan, address(), UA_PUBLIC, SECRET)               # switched on after the email
    assert not any(reminders.run_once(at(18)).values()) and service["posts"] == []
    with db.session_scope() as s:
        assert sorted(s.scalars(select(ReminderLog.kind))) == ["p:termin", "termin"]
    booked_tomorrow(ivan, 11)                                            # a later booking: its own reminder
    service["answers"][address()] = 503
    assert reminders.run_once(at(18)) == {"clanarina": 0, "termin": 0, "push": 0, "failed": 1}
    service["answers"][address()] = RuntimeError("no network")
    assert reminders.run_once(at(18))["failed"] == 1
    monkeypatch.setattr(config, "email_enabled", lambda: False)
    service["answers"].clear()                                           # back: tried again
    assert reminders.run_once(at(19)) == {"clanarina": 0, "termin": 0, "push": 1, "failed": 0}
    assert service["posts"][-1][1]["body"].count("\n") == 0 and "11:00" in service["posts"][-1][1]["body"]
    assert not any(reminders.run_once(at(20)).values()) and len(mails) == 1
    monkeypatch.setattr(config, "email_enabled", lambda: True)
    booked_tomorrow(ivan, 12)
    service["answers"][address()] = 410                                  # the phone's browser forgot it
    assert reminders.run_once(at(20)) == {"clanarina": 0, "termin": 0, "push": 0, "failed": 1}
    assert db.push_devices() == {}
    assert reminders.run_once(at(20)) == {"clanarina": 0, "termin": 1, "push": 0, "failed": 0}
    assert len(mails) == 2


def test_each_email_goes_only_while_it_is_on_and_never_to_a_member_notified(service, mails):
    """Staff's switches (5.12.2026): every way off, nothing goes nor is
    claimed; the emails on, the notifications too, ivan with a device is
    notified of both his reminders, ana without one mailed both."""
    ivan, ana = make_user("ivan@test.local", plans=("grupni",)), make_user("ana@test.local", plans=("grupni",))
    db.add_push_device(ivan, address(1), UA_PUBLIC, SECRET)
    for uid in (ivan, ana):
        booked_tomorrow(uid, 9)
        due_soon(uid, "grupni")
    settings(expiring_on=False, expiring_email_on=False, termin_on=False, termin_email_on=False)
    assert not any(reminders.run_once(at(18)).values())
    with db.session_scope() as s:
        assert s.scalar(select(func.count()).select_from(ReminderLog)) == 0
    settings(termin_email_on=True)
    assert reminders.run_once(at(18)) == {"clanarina": 1, "termin": 1, "push": 2, "failed": 0}
    assert {to for to, _ in mails} == {"ana@test.local"} and {url for url, *_ in service["posts"]} == {address(1)}


def test_a_device_that_is_gone_is_forgotten_and_the_rest_still_get_it(service, mails):
    ivan, ana = make_user("ivan@test.local", plans=("grupni",)), make_user("ana@test.local", plans=("grupni",))
    for uid, n in ((ivan, 1), (ivan, 2), (ana, 3)):
        db.add_push_device(uid, address(n), UA_PUBLIC, SECRET)
    for uid in (ivan, ana):
        booked_tomorrow(uid, 9)
    service["answers"] = {address(1): 410, address(3): 404}
    assert reminders.run_once(at(17)) == {"clanarina": 0, "termin": 0, "push": 1, "failed": 1}
    assert {u: [d.endpoint for d in ds] for u, ds in db.push_devices().items()} == {ivan: [address(2)]}
    db.add_push_device(ana, address(4), UA_PUBLIC, SECRET)               # on anew that evening: still reminded
    assert reminders.run_once(at(18))["push"] == 1 and service["posts"][-1][0] == address(4)


def test_two_passes_at_once_notify_once(service, mails):
    ivan = make_user("ivan@test.local", plans=("grupni",))
    db.add_push_device(ivan, address(), UA_PUBLIC, SECRET)
    booked_tomorrow(ivan, 9); due_soon(ivan, "grupni")
    gate = threading.Barrier(4)

    def run() -> None:
        gate.wait()
        reminders.run_once(at(17))

    threads = [threading.Thread(target=run) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert sorted(m["tag"] for _, m, _ in service["posts"]) == ["clanarina-grupni", "termin"]


def test_a_very_long_day_still_fits_one_message(service, mails):
    ivan = make_user("ivan@test.local", plans=("grupni",))
    with db.session_scope() as s:
        from qmt.models import Membership
        s.scalar(select(Membership)).sessions_per_cycle = 16
    db.add_push_device(ivan, address(), UA_PUBLIC, SECRET)
    for hour in range(7, 19):
        booked_tomorrow(ivan, hour, "Č" * 80)
    assert reminders.run_once(at(17))["push"] == 1
    assert service["posts"][0][1]["body"].count("\n") == 7               # eight lines
    for plan in ("p:clanarina", "p:termin"):
        assert len(plan) <= ReminderLog.__table__.c.kind.type.length


def test_who_sends_is_an_https_address_or_the_studio_s_email(monkeypatch):
    monkeypatch.setattr(config, "PUBLIC_BASE_URL", "https://qmt.example")
    assert reminders._subject() == "https://qmt.example"
    monkeypatch.setattr(config, "PUBLIC_BASE_URL", "http://localhost:8100")
    assert reminders._subject() == f"mailto:{config.STUDIO_EMAIL}"


# ---------- the service worker, the migration ----------

SW = pathlib.Path(__file__).resolve().parent.parent / "src" / "qmt" / "web" / "static" / "sw.js"


def test_the_service_worker_shows_every_message_and_opens_only_its_own_pages():
    """sw.js run in node with a browser's few objects: a message, one that
    is none of ours, a tap to a page, to one already open, and to another
    site."""
    if subprocess.run(["which", "node"], capture_output=True).returncode:
        pytest.skip("no node")
    script = """
const on = {}, shown = [], opened = [], focused = [];
let windows = [];
const self = { addEventListener: (k, f) => on[k] = f, skipWaiting() {}, registration: {
    showNotification: (t, o) => { shown.push([t, o]); return Promise.resolve(); } },
  clients: { claim() {}, matchAll: () => Promise.resolve(windows), openWindow: u => { opened.push(u); return Promise.resolve(); } } };
const location = { origin: "https://qmt.example" }, caches = {};
""" + SW.read_text() + """
const waits = [];
const push = data => on.push({ data, waitUntil: p => waits.push(p) });
push({ json: () => ({ title: "Sutra imaš trening", body: "a", url: "/raspored", tag: "termin" }) });
push({ json: () => { throw new Error("no JSON"); } });
push(null);
const tap = url => on.notificationclick({ notification: { close() {}, data: url === undefined ? null : { url } },
                                          waitUntil: p => waits.push(p) });
(async () => {
  for (const u of ["/uplata/grupni", "https://evil.example/x", "//evil.example/x", "javascript:alert(1)", undefined, "http://["]) {
    tap(u); await Promise.all(waits);
  }
  windows = [{ url: "https://qmt.example/dvoranski/trening/7", focus: () => focused.push("training") },
             { url: "https://qmt.example/raspored?week=2026-11-30", focus: () => focused.push("raspored") }];
  tap("/raspored"); tap("/uplata/grupni"); await Promise.all(waits);
  await new Promise(r => setTimeout(r, 20));
  console.log(JSON.stringify({ shown, opened, focused }));
})();
"""
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    assert [t for t, _ in got["shown"]] == ["Sutra imaš trening", "QMT", "QMT"]       # each message shows one
    assert got["shown"][0][1]["data"] == {"url": "/raspored"} and got["shown"][0][1]["tag"] == "termin"
    home = "https://qmt.example/"
    assert got["opened"] == [home + "uplata/grupni", home, home, home, home, home, home + "uplata/grupni"]
    assert got["focused"] == ["raspored"]                                             # a training is never led away
    assert 'const VERSION = "qmt-v7"' in SW.read_text()     # v4 brought these; v5 (7.12.2026) the designer's palette, v6 her second round, v7 (15.12.2026) the manifest's portrait lock gone


def test_the_migration_makes_two_empty_tables_and_back():
    path = pathlib.Path(__file__).resolve().parent.parent / "alembic" / "versions" / "a9d4e1c7b356_push.py"
    spec = importlib.util.spec_from_file_location(path.stem, path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    uid = make_user("ivan@test.local")
    with db.engine.connect() as conn:
        with conn.begin() as tx:
            with Operations.context(MigrationContext.configure(conn)):
                migration.downgrade()
                assert conn.execute(sa_text("SELECT to_regclass('push_devices'), to_regclass('push_keys')")).one() == (None, None)
                migration.upgrade()
            assert conn.execute(sa_text("SELECT count(*) FROM push_keys")).scalar() == 0
            add = sa_text("INSERT INTO push_devices (user_id, endpoint, p256dh, secret) VALUES (:u, 'e', 'p', 's')")
            conn.execute(add, {"u": uid})
            with pytest.raises(Exception, match="uq_push_device"), conn.begin_nested():
                conn.execute(add, {"u": uid})
            conn.execute(sa_text("DELETE FROM users WHERE id = :u"), {"u": uid})
            assert conn.execute(sa_text("SELECT count(*) FROM push_devices")).scalar() == 0
            with pytest.raises(Exception, match="ck_push_keys_one"), conn.begin_nested():
                conn.execute(sa_text("INSERT INTO push_keys (id, private, public) VALUES (2, 'a', 'b')"))
            tx.rollback()


# ---------- the profile's card, in the browser ----------

PORT = 8118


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


# A browser's own push, which no headless browser has: the permission, the
# subscription (kept over a reload), and what was asked of them.
FAKE = """
(() => {
  const F = window.F = Object.assign({ perm: "default", next: "granted", sub: null, log: [] },
                                     JSON.parse(sessionStorage.getItem("F") || "{}"));
  const keep = () => sessionStorage.setItem("F", JSON.stringify({ perm: F.perm, sub: F.sub }));
  const raw = t => Uint8Array.from(atob(t.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((t.length + 3) % 4)), c => c.charCodeAt(0)).buffer;
  const made = s => s && { endpoint: s.endpoint, options: { applicationServerKey: raw(s.key) },
    getKey: k => raw(k === "auth" ? "SECRET" : "UA_PUBLIC"),
    unsubscribe: () => { F.log.push("unsubscribe"); F.sub = null; keep(); return Promise.resolve(true); } };
  const b64 = a => btoa(String.fromCharCode.apply(null, a)).replace(/\\+/g, "-").replace(/\\//g, "_").replace(/=+$/, "");
  const set = (o, k, v) => Object.defineProperty(o, k, { configurable: true, value: v });
  set(window, "Notification", { get permission() { return F.perm; },
    requestPermission: () => { F.log.push("asked"); F.perm = F.next; keep(); return Promise.resolve(F.perm); } });
  set(window, "PushManager", function () {});
  set(navigator, "serviceWorker", { register: () => Promise.resolve(), ready: Promise.resolve({ pushManager: {
    getSubscription: () => Promise.resolve(made(F.sub)),
    subscribe: o => { F.log.push("subscribe:" + o.userVisibleOnly);
      F.sub = { endpoint: "ADDRESS", key: b64(o.applicationServerKey) }; keep(); return Promise.resolve(made(F.sub)); } } }) });
})();
""".replace("SECRET", SECRET).replace("UA_PUBLIC", UA_PUBLIC).replace("ADDRESS", address(5))

CARD = """() => ({
  shown: !document.getElementById("push").hidden,
  state: [...document.querySelectorAll("#push [data-state]:not([hidden])")].map(x => x.dataset.state).join(),
  say: [...document.querySelectorAll("#push [data-say]:not([hidden])")].map(x => x.dataset.say).join(),
  off: [...document.querySelectorAll("#push [data-do]")].some(b => b.disabled),
  log: window.F ? window.F.log.join() : "",
  out: document.querySelector('form[action="/logout"] [name="uredaj"]').value,
  wide: document.documentElement.scrollWidth - innerWidth })"""


def card_page(p, server: str, width: int = 390, fake: str = FAKE, **kw):
    browser_ = p.chromium.launch()
    ctx = browser_.new_context(viewport={"width": width, "height": 800}, has_touch=True, is_mobile=True,
                               service_workers="block", **kw)
    ctx.add_cookies([{"name": "session", "value": client_for("ivan@test.local").cookies.get("session"), "url": server}])
    page = ctx.new_page()
    page.add_init_script(fake)
    page.on("pageerror", lambda e: pytest.fail(str(e)))
    page.goto(server + "/profil", wait_until="load")
    return browser_, page


def until(page, state: str, say: str = "") -> dict:
    page.wait_for_function("([s, y]) => { const c = (%s)(); return c.shown && c.state === s && c.say === y && !c.off; }"
                           % CARD, arg=[state, say], timeout=8000)
    return page.evaluate(CARD)


@pytest.mark.parametrize("width", [390, 360])
def test_phone_the_card_switches_them_on_tries_them_and_off(server, service, width):
    pw = pytest.importorskip("playwright.sync_api")
    ivan = make_user("ivan@test.local")
    with pw.sync_playwright() as p:
        browser_, page = card_page(p, server, width)
        seen = until(page, "off")
        assert seen["log"] == "" and seen["wide"] <= 0                    # nothing asked before a press
        page.locator('#push [data-do="on"]').tap()
        seen = until(page, "on")
        assert seen["log"] == "asked,subscribe:true" and seen["wide"] <= 0
        (device,) = db.push_devices()[ivan]
        assert (device.endpoint, device.p256dh, device.secret) == (address(5), UA_PUBLIC, SECRET)
        assert seen["out"] == address(5)                                  # "Odjava" takes it along at once
        assert page.evaluate("F.sub.key") == db.push_keys().public
        page.locator('#push [data-do="test"]').tap()
        until(page, "on", "sent")
        assert [m["tag"] for _, m, _ in service["posts"]] == ["proba"]
        page.locator('#push [data-do="test"]').tap()
        until(page, "on", "wait")
        for b in page.locator("#push button:visible").all():
            assert b.bounding_box()["height"] >= 32
        page.reload(wait_until="load")                                    # it is what the browser and the server say
        seen = until(page, "on")
        assert seen["log"] == ""
        page.wait_for_function("a => (%s)().out === a" % CARD, arg=address(5))
        page.locator('#push [data-do="off"]').tap()
        seen = until(page, "off")
        assert db.push_devices() == {} and seen["out"] == ""
        page.wait_for_function("F.sub === null")
        browser_.close()


def test_phone_a_press_the_server_refuses_leaves_nothing_behind(server):
    """Else the browser would say it is on and nothing would ever come."""
    pw = pytest.importorskip("playwright.sync_api")
    make_user("ivan@test.local")
    with pw.sync_playwright() as p:
        browser_, page = card_page(p, server)
        until(page, "off")
        page.route("**/profil/obavijesti", lambda route: route.fulfill(status=500, body=""))
        page.locator('#push [data-do="on"]').tap()
        seen = until(page, "off", "failed")
        assert seen["log"] == "asked,subscribe:true,unsubscribe" and db.push_devices() == {}
        page.unroute("**/profil/obavijesti")
        page.locator('#push [data-do="on"]').tap()
        until(page, "on")
        page.route("**/profil/obavijesti/iskljuci", lambda route: route.abort())
        page.locator('#push [data-do="off"]').tap()
        until(page, "on", "failed")                                       # still on, and it says so
        assert len(db.push_devices()) == 1
        browser_.close()


def test_phone_blocked_closed_and_another_key_or_member(server):
    """The permission refused or closed unanswered; a subscription made
    with another key (this app's was made anew) is replaced; one the
    server gave to someone else is off here."""
    pw = pytest.importorskip("playwright.sync_api")
    ivan, ana = make_user("ivan@test.local"), make_user("ana@test.local")
    with pw.sync_playwright() as p:
        browser_, page = card_page(p, server)
        until(page, "off")
        page.evaluate("F.next = 'default'")
        page.locator('#push [data-do="on"]').tap()
        assert until(page, "off")["log"] == "asked" and db.push_devices() == {}
        page.evaluate("F.next = 'denied'")
        page.locator('#push [data-do="on"]').tap()
        assert until(page, "blocked")["log"] == "asked,asked"
        page.reload(wait_until="load")
        until(page, "blocked")
        page.evaluate("k => sessionStorage.setItem('F', JSON.stringify({perm: 'granted', sub: {endpoint: 'https://fcm.googleapis.com/old', key: k}}))",
                      push.new_keys().public)
        page.reload(wait_until="load")
        until(page, "off")                                                # subscribed, but not with this key
        page.locator('#push [data-do="on"]').tap()
        assert until(page, "on")["log"] == "asked,unsubscribe,subscribe:true"
        assert [d.endpoint for d in db.push_devices()[ivan]] == [address(5)]
        db.add_push_device(ana, address(5), UA_PUBLIC, SECRET)
        page.reload(wait_until="load")
        until(page, "off")
        # "Odjava" names this browser (ana's now, so she keeps it)
        page.wait_for_function("a => (%s)().out === a" % CARD, arg=address(5))
        browser_.close()


def test_phone_an_iphone_outside_the_home_screen_app_is_told_how(server):
    pw = pytest.importorskip("playwright.sync_api")
    make_user("ivan@test.local")
    none = "delete window.PushManager; delete Window.prototype.PushManager; try { Object.defineProperty(window, 'PushManager', {configurable: true, value: 1}); delete window.PushManager; } catch (e) {}"
    iphone = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1"
    android = "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Mobile Safari/537.36"
    with pw.sync_playwright() as p:
        for agent, state, words in ((iphone, "ios", "Dodaj na početni zaslon"), (android, "none", "ne podržava")):
            browser_, page = card_page(p, server, fake=none, user_agent=agent)
            assert page.evaluate("'PushManager' in window") is False
            assert until(page, state)["wide"] <= 0
            assert words in page.locator(f'#push [data-state="{state}"]').inner_text()
            browser_.close()


# the reminder's card, in the browser (5.12.2026): the phone's card and the
# install banner kept away (qmt-phone, qmt-a2hs) unless a test says
QUIET = "if (!sessionStorage.getItem('quiet')) { sessionStorage.setItem('quiet', '1'); " \
        "localStorage.setItem('qmt-phone', String(Date.now())); localStorage.setItem('qmt-a2hs', 'installed'); }"
REMINDER = """() => ({
  shown: !document.getElementById("pushCard").hidden,
  phone: !!document.getElementById("phoneCard") && !document.getElementById("phoneCard").hidden,
  say: document.querySelector("#pushCard .push-card-say").hidden ? "" : document.querySelector("#pushCard .push-card-say").textContent,
  go: !document.getElementById("pushCardGo").hidden,
  log: window.F ? window.F.log.join() : "",
  out: document.querySelector('form[action="/logout"] [name="uredaj"]').value,
  wide: document.documentElement.scrollWidth - innerWidth })"""


def reminder_page(p, server: str, before: str = "", quiet: bool = True, width: int = 390):
    browser_ = p.chromium.launch()
    ctx = browser_.new_context(viewport={"width": width, "height": 800}, has_touch=True, is_mobile=True,
                               service_workers="block")
    ctx.add_cookies([{"name": "session", "value": client_for("ivan@test.local").cookies.get("session"), "url": server}])
    page = ctx.new_page()
    if quiet:
        page.add_init_script(QUIET)
    if before:
        page.add_init_script(before)
    page.add_init_script(FAKE)
    page.on("pageerror", lambda e: pytest.fail(str(e)))
    page.goto(server + "/raspored", wait_until="load")
    return browser_, page


def seen_card(page) -> dict:
    page.wait_for_timeout(300)                     # an allowed browser's subscription is asked first
    return page.evaluate(REMINDER)


@pytest.mark.parametrize("width", [390, 360])
def test_phone_the_reminder_switches_them_on_in_one_press_and_then_says_no_more(server, service, width):
    """The owner: "ask them to turn on notifications every month". Shown to
    a browser that has them not, nothing asked before the press; "Uključi"
    asks the browser, subscribes with the app's key, tells the server,
    says so and goes; with them on it is never shown again."""
    pw = pytest.importorskip("playwright.sync_api")
    ivan = make_user("ivan@test.local")
    with pw.sync_playwright() as p:
        browser_, page = reminder_page(p, server, width=width)
        card = seen_card(page)
        assert card["shown"] and card["log"] == "" and card["wide"] <= 0
        assert page.locator("#pushCardGo").bounding_box()["height"] >= 32
        page.locator("#pushCardGo").tap()
        page.wait_for_function("(%s)().say !== ''" % REMINDER, timeout=8000)
        card = page.evaluate(REMINDER)
        assert card["say"] == "✓ Obavijesti su uključene na ovom uređaju." and not card["go"]
        assert card["log"] == "asked,subscribe:true" and card["out"] == address(5)
        assert [d.endpoint for d in db.push_devices()[ivan]] == [address(5)]
        assert page.evaluate("F.sub.key") == db.push_keys().public
        page.wait_for_function("document.getElementById('pushCard').hidden", timeout=8000)
        page.reload(wait_until="load")
        assert not seen_card(page)["shown"]
        browser_.close()


def test_phone_the_reminder_later_is_a_month_and_a_refusal_is_for_good(server, service):
    """✕ ("Kasnije") and the browser's question closed unanswered keep it
    away a month (shown again after it); the browser's refusal for good;
    a failed press says where else, and leaves no subscription behind;
    on a load the phone's card shows, it waits."""
    pw = pytest.importorskip("playwright.sync_api")
    ivan = make_user("ivan@test.local")
    month_ago = "localStorage.setItem('qmt-push-ask', String(Date.now() - 31 * 24 * 3600 * 1000))"
    with pw.sync_playwright() as p:
        browser_, page = reminder_page(p, server)
        assert seen_card(page)["shown"]
        page.locator("#pushCard .phone-x").tap()
        assert not page.evaluate(REMINDER)["shown"]
        page.reload(wait_until="load")
        assert not seen_card(page)["shown"]
        page.evaluate(month_ago)
        page.reload(wait_until="load")
        assert seen_card(page)["shown"]
        page.evaluate("F.next = 'default'")                                   # closed unanswered
        page.locator("#pushCardGo").tap()
        page.wait_for_function("document.getElementById('pushCard').hidden", timeout=8000)
        page.reload(wait_until="load")
        assert not seen_card(page)["shown"] and page.evaluate("F.log.join()") == ""
        page.evaluate(month_ago)
        page.reload(wait_until="load")
        page.route("**/profil/obavijesti", lambda route: route.fulfill(status=500, body=""))
        page.evaluate("F.next = 'granted'")
        page.locator("#pushCardGo").tap()
        page.wait_for_function("(%s)().say !== ''" % REMINDER, timeout=8000)
        card = page.evaluate(REMINDER)
        assert card["say"] == "Nije uspjelo. Možeš ih uključiti u profilu, pod Obavijesti." and card["go"]
        assert card["log"] == "asked,subscribe:true,unsubscribe" and db.push_devices() == {}
        page.unroute("**/profil/obavijesti")
        page.evaluate("F.perm = 'denied'; sessionStorage.setItem('F', JSON.stringify({perm: 'denied', sub: null}))")
        page.reload(wait_until="load")
        assert not seen_card(page)["shown"]                                  # refused: never asked here again
        browser_.close()
        browser_, page = reminder_page(p, server, quiet=False,
                                       before="localStorage.setItem('qmt-a2hs', 'installed')")
        card = seen_card(page)
        assert card["phone"] and not card["shown"]                           # no phone number: that card first
        browser_.close()
    assert ivan


def test_the_day_the_paid_month_ends_says_the_grace_week_began_once(service, mails):
    """The owner, 3.12.2026: "a push notification on the day their sub runs
    out telling them they are in their grace period". On the plan's
    next_payment day, from 09:00, once per cycle, a notification alone (no
    email); not a day before nor after, not for a plan held by termini, nor
    for a member with no device. Paid again, the next cycle has its own."""
    from qmt.models import Membership

    ivan = make_user("ivan@test.local", plans=("grupni", "online"))
    ana = make_user("ana@test.local", plans=("grupni",))                   # no device
    luka = make_user("luka@test.local", plans=("grupni",))
    db.record_payment(ivan, "reformer", slots=4)                             # by termini: no grace week
    db.add_push_device(ivan, address(1), UA_PUBLIC, SECRET)
    db.add_push_device(luka, address(2), UA_PUBLIC, SECRET)
    today = config.today()

    def ends(uid: int, plan: str, day) -> None:
        with db.session_scope() as s:
            s.scalar(select(Membership).where(Membership.user_id == uid, Membership.plan == plan)).next_payment = day

    for uid, plan in ((ivan, "grupni"), (ivan, "online"), (ana, "grupni")):
        ends(uid, plan, today)
    ends(luka, "grupni", today + timedelta(days=1))                          # tomorrow: not yet
    for hour in (7, 8):
        assert not any(reminders.run_once(at(hour)).values())               # before 09:00 none
    assert reminders.run_once(at(9)) == {"clanarina": 0, "termin": 0, "push": 2, "failed": 0}
    due = today + timedelta(days=Membership.GRACE_DAYS)
    got = sorted((m["tag"], m["title"], m["body"], m["url"]) for _, m, _ in service["posts"])
    assert got == [
        ("istekla-grupni", "Članarina je istekla",
         f"Grupni trening: uplati najkasnije do {due:%-d.%-m.%Y.} Do tada još možeš trenirati i rezervirati.",
         "/uplata/grupni"),
        ("istekla-online", "Članarina je istekla",
         f"Online trening: uplati najkasnije do {due:%-d.%-m.%Y.} Do tada još možeš trenirati i rezervirati.",
         "/moja-clanarina")]
    assert {url for url, *_ in service["posts"]} == {address(1)} and mails == []
    assert all(h["TTL"] == str(reminders.TTL_MEMBERSHIP) for *_, h in service["posts"])
    service["posts"].clear()
    for hour in (10, 15, 20):
        assert not any(reminders.run_once(at(hour)).values())               # once
    ends(ivan, "grupni", today - timedelta(days=1))                          # yesterday's: not again, not late
    assert not any(reminders.run_once(at(11)).values())
    ends(ivan, "grupni", today)                                              # the same cycle: claimed already
    assert not any(reminders.run_once(at(11)).values())
    ends(ivan, "grupni", today + timedelta(days=31))                         # paid: a new cycle, its own day
    assert not any(reminders.run_once(at(12)).values()) and service["posts"] == []
    with db.session_scope() as s:
        assert sorted(s.scalars(select(ReminderLog.ref).where(ReminderLog.kind == "p:istekla"))) == [
            f"grupni:{today.isoformat()}", f"online:{today.isoformat()}"]


def test_a_payment_day_after_kraj_brings_the_grace_notification_on_that_day(service, mails):
    """9.12.2026 ("Sljedeća uplata" after Kraj, db.set_pay_day): the
    notification that the grace week began goes on the payment day
    (db.memberships_entering_grace, a statement), not on Kraj: on Kraj the
    plan simply runs. Its words say dospijeće, a week after the payment
    day; its ref is the cycle's Kraj, as every reminder's."""
    from qmt.models import Membership

    ivan = make_user("ivan@test.local", plans=("grupni",))
    db.add_push_device(ivan, address(1), UA_PUBLIC, SECRET)
    today = config.today()

    def kraj(day) -> None:
        with db.session_scope() as s:
            s.scalar(select(Membership).where(Membership.user_id == ivan)).next_payment = day

    kraj(today)                                                              # Kraj today, the payment day in 3
    db.set_pay_day(ivan, "grupni", today + timedelta(days=3))
    assert db.memberships_entering_grace(today) == [] and not any(reminders.run_once(at(9)).values())
    kraj(today - timedelta(days=3))                                          # the same 3 days: today is the day
    assert [u.id for u, _ in db.memberships_entering_grace(today)] == [ivan]
    assert reminders.run_once(at(9)) == {"clanarina": 0, "termin": 0, "push": 1, "failed": 0}
    due = today + timedelta(days=Membership.GRACE_DAYS)
    assert [(m["title"], m["body"]) for _, m, _ in service["posts"]] == [
        ("Članarina je istekla", f"Grupni trening: uplati najkasnije do {due:%-d.%-m.%Y.} Do tada još možeš trenirati i "
                                 "rezervirati.")]
    with db.session_scope() as s:
        assert list(s.scalars(select(ReminderLog.ref).where(ReminderLog.user_id == ivan))) == [
            f"grupni:{(today - timedelta(days=3)).isoformat()}"]
    assert mails == []


def test_the_grace_notification_fails_and_comes_again_and_two_passes_send_it_once(service, mails):
    """Its claim goes back when no device took it, so the next pass tries
    again that day; two passes at once send it once."""
    from qmt.models import Membership

    ivan = make_user("ivan@test.local", plans=("grupni",))
    db.add_push_device(ivan, address(), UA_PUBLIC, SECRET)
    with db.session_scope() as s:
        s.scalar(select(Membership).where(Membership.user_id == ivan)).next_payment = config.today()
    service["answers"][address()] = 503
    assert reminders.run_once(at(9)) == {"clanarina": 0, "termin": 0, "push": 0, "failed": 1}
    service["answers"].clear()
    gate, got = threading.Barrier(2), []

    def run():
        gate.wait()
        got.append(reminders.run_once(at(10))["push"])

    threads = [threading.Thread(target=run) for _ in range(2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(got) == [0, 1] and len(service["posts"]) == 2           # the failed one, then the one that went


# ---------- the automatic notifications, as staff set them (5.12.2026) ----------
#
# The owner: "Can we have a section in the "poruke" tab where Amir can turn
# on/control the automated push notifications. He needs one going to users for
# which the subscription is running out and a second one on Sundays as a
# reminder to everyone to remember to book their training time slots."

def settings(**changes) -> None:
    db.set_push_settings({**vars(db.PUSH_SETTINGS_DEFAULT), **changes}, None)


def sunday_at(hour: int, weeks: int = 0) -> datetime:
    """The coming Sunday (today when it is one), `weeks` later, at `hour`:05."""
    today = config.today()
    day = today + timedelta(days=(6 - today.weekday()) % 7 + 7 * weeks)
    return datetime(day.year, day.month, day.day, hour, 5, tzinfo=config.TZ)


def tags(service) -> list[tuple[str, str]]:
    return [(url, message["tag"]) for url, message, _ in service["posts"]]


def test_staff_set_the_automatic_notifications_on_obavijesti():
    """The card on Poruke → Obavijesti: the defaults (the three that were
    always sent on, 3 days before; the Sunday one off), a save of every
    setting at once (a box not ticked off), a refusal drawn again as typed
    with its sentence; a member reaches none of it."""
    make_user("trener@test.local", is_trainer=True)
    make_user("ivan@test.local")
    t = client_for("trener@test.local")
    page = t.get("/poruke/obavijesti").text
    assert 'id="automatske"' in page and 'name="expiring_on" value="1" checked' in page
    assert 'name="sunday_on" value="1">' in page and '<option value="3" selected>3</option>' in page
    # 5.12.2026: each reminder's email beside its notification, the termini's own row
    for on in ("expiring_email_on", "slots_on", "slots_email_on"):
        assert f'name="{on}" value="1" checked' in page
    assert 'name="termin_email_on" value="1">' in page and '<option value="7" selected>7</option>' in page
    r = t.post("/poruke/automatske", data={"expiring_on": "1", "expiring_days": "5", "termin_on": "1", "sunday_on": "1",
                                            "sunday_hour": "19", "sunday_title": " Rezerviraj  termine ",
                                            "sunday_body": "Novi tjedan je otvoren.", "slots_days": "10",
                                            "termin_email_on": "1"}, follow_redirects=False)
    assert unquote(r.headers["location"]) == "/poruke/obavijesti?ok=Automatske obavijesti su spremljene.#automatske"
    cfg = db.push_settings()
    assert (cfg.expiring_on, cfg.expiring_days, cfg.grace_on, cfg.termin_on, cfg.sunday_on, cfg.sunday_hour,
            cfg.sunday_title, cfg.sunday_body, cfg.sunday_skip_booked) == \
        (True, 5, False, True, True, 19, "Rezerviraj termine", "Novi tjedan je otvoren.", False)
    assert (cfg.expiring_email_on, cfg.slots_on, cfg.slots_email_on, cfg.slots_days, cfg.termin_email_on) == \
        (False, False, False, 10, True)
    for bad, said in (({"sunday_title": ""}, db.NO_PUSH_WORDS), ({"sunday_hour": "22"}, "Sat mora biti od 8 do 20."),
                      ({"expiring_days": "9"}, "Broj dana mora biti od 1 do 7."),
                      ({"slots_days": "2"}, "Broj dana za termine mora biti od 3 do 14."),
                      ({"sunday_body": "x" * 201}, db.LONG_PUSH_WORDS)):
        r = t.post("/poruke/automatske", data={"sunday_hour": "18", "expiring_days": "3", "sunday_title": "Naslov",
                                                "sunday_body": "Tekst", **bad})
        assert r.status_code == 200 and said in r.text, bad
    assert db.push_settings().expiring_days == 5                         # nothing saved by a refusal
    ci = client_for("ivan@test.local")
    assert ci.get("/poruke/obavijesti").status_code == 403 and ci.post("/poruke/automatske", data={}).status_code == 403


def test_each_automatic_notification_goes_only_while_it_is_on(service, mails):
    """Switched off, the membership's and tomorrow's termin's notifications
    are not sent: their emails go in their place, while those are on (the
    termin's here switched on), and the reminder has gone; switched on
    again, a new one goes as a notification; the grace week's the same."""
    from qmt.models import Membership

    ivan = make_user("ivan@test.local", plans=("grupni",))
    luka = make_user("luka@test.local", plans=("grupni",))
    db.add_push_device(ivan, address(1), UA_PUBLIC, SECRET)
    db.add_push_device(luka, address(2), UA_PUBLIC, SECRET)
    booked_tomorrow(ivan, 9)
    due_soon(ivan, "grupni")
    with db.session_scope() as s:
        s.scalar(select(Membership).where(Membership.user_id == luka)).next_payment = config.today()
    settings(expiring_on=False, termin_on=False, grace_on=False, termin_email_on=True)
    assert reminders.run_once(at(18)) == {"clanarina": 1, "termin": 1, "push": 0, "failed": 0}
    assert service["posts"] == []
    settings()
    booked_tomorrow(ivan, 11)
    assert reminders.run_once(at(19)) == {"clanarina": 0, "termin": 0, "push": 2, "failed": 0}
    assert sorted(tags(service)) == [(address(1), "termin"), (address(2), "istekla-grupni")]
    [termin] = [m["body"] for _, m, _ in service["posts"] if m["tag"] == "termin"]
    assert "11:00" in termin and "09:00" not in termin


def test_the_membership_reminder_takes_staff_s_days_both_ways(service, mails):
    """Its dospijeće in two days: with staff's 1 day before, neither ivan's
    notification nor ana's email yet; with 2, both go, once."""
    ivan = make_user("ivan@test.local", plans=("grupni",))
    ana = make_user("ana@test.local", plans=("grupni",))
    db.add_push_device(ivan, address(1), UA_PUBLIC, SECRET)
    due_soon(ivan, "grupni")
    due_soon(ana, "grupni")
    settings(expiring_days=1)
    assert not any(reminders.run_once(at(10)).values())
    settings(expiring_days=2)
    assert reminders.run_once(at(11)) == {"clanarina": 1, "termin": 0, "push": 1, "failed": 0}
    assert not any(reminders.run_once(at(12)).values())
    assert tags(service) == [(address(1), "clanarina-grupni")] and [to for to, _ in mails] == ["ana@test.local"]


def test_the_sunday_reminder_goes_to_gym_members_once_a_sunday(service):
    """Switched on: on a Sunday from its hour, to a member with a device and
    a gym plan running; not to one with the online plan alone, nor to a
    staff account, nor to one with a termin booked in the coming week while
    staff pass those over; once a Sunday; the next Sunday again; never on
    another day; switched off, never."""
    ivan = make_user("ivan@test.local", plans=("grupni",))
    ana = make_user("ana@test.local", plans=("grupni",))
    sara = make_user("sara@test.local", plans=("online",))
    trener = make_user("trener@test.local", is_trainer=True)
    for n, uid in enumerate((ivan, ana, sara, trener), start=1):
        db.add_push_device(uid, address(n), UA_PUBLIC, SECRET)
    monday = sunday_at(18).date() + timedelta(days=1)
    db.book(ana, db.add_oneoff_session("Grupni trening", datetime(monday.year, monday.month, monday.day, 18,
                                                                    tzinfo=config.TZ), 60, 8, None))
    settings(sunday_on=True, sunday_hour=18, termin_on=False)
    assert reminders.run_once(sunday_at(19) - timedelta(days=1))["push"] == 0          # a Saturday
    assert reminders.run_once(sunday_at(17))["push"] == 0                              # before its hour
    assert reminders.run_once(sunday_at(18)) == {"clanarina": 0, "termin": 0, "push": 1, "failed": 0}
    [(url, message, _)] = service["posts"]
    assert url == address(1) and message == {"title": db.PUSH_SETTINGS_DEFAULT.sunday_title,
                                             "body": db.PUSH_SETTINGS_DEFAULT.sunday_body, "url": "/raspored",
                                             "tag": "nedjelja"}
    assert reminders.run_once(sunday_at(20))["push"] == 0                              # once a Sunday
    settings(sunday_on=True, sunday_hour=18, termin_on=False, sunday_skip_booked=False)
    assert reminders.run_once(sunday_at(20))["push"] == 1 and tags(service)[-1] == (address(2), "nedjelja")
    assert reminders.run_once(sunday_at(18, weeks=1))["push"] == 2                     # the next Sunday
    settings(sunday_on=False)
    assert reminders.run_once(sunday_at(18, weeks=2))["push"] == 0


def test_the_sunday_reminder_s_test_goes_to_one_s_own_phone(service):
    """"Pošalji meni probno": the words as typed, to the sender's devices
    alone, nothing saved; empty words, or no device of his, say so."""
    from qmt.web import app as web

    trener = make_user("trener@test.local", is_trainer=True)
    ivan = make_user("ivan@test.local", plans=("grupni",))
    db.add_push_device(ivan, address(9), UA_PUBLIC, SECRET)
    t = client_for("trener@test.local")
    ask = lambda **form: t.post("/poruke/automatske/proba", data={"sunday_hour": "18", "expiring_days": "3", **form},
                                headers={"X-Proba": "1"}).json()
    assert ask(sunday_title="Naslov", sunday_body="Tekst") == {"ok": False, "say": web.NO_OWN_DEVICE}
    db.add_push_device(trener, address(1), UA_PUBLIC, SECRET)
    assert ask(sunday_title="", sunday_body="Tekst") == {"ok": False, "say": db.NO_PUSH_WORDS}
    assert ask(sunday_title="Rezerviraj", sunday_body="Novi tjedan") == {"ok": True, "say": "Probna obavijest je poslana na tvoje uređaje."}
    assert [(url, m["title"], m["body"], m["tag"]) for url, m, _ in service["posts"]] == \
        [(address(1), "Rezerviraj", "Novi tjedan", "nedjelja")]
    assert vars(db.push_settings()) == vars(db.PUSH_SETTINGS_DEFAULT)


def test_the_push_settings_migration_and_back():
    path = pathlib.Path(__file__).resolve().parent.parent / "alembic" / "versions" / "d6b2f8c4e715_push_settings.py"
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mig = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mig)
    assert mig.down_revision == "c3f8e1a6b527"
    with db.engine.connect() as conn:
        with conn.begin() as tx:
            def run(step):
                with Operations.context(MigrationContext.configure(conn)):
                    step()

            run(mig.downgrade)
            assert conn.execute(sa_text("SELECT to_regclass('push_settings')")).scalar() is None
            run(mig.upgrade)
            add = ("INSERT INTO push_settings (id, expiring_on, expiring_days, grace_on, termin_on, sunday_on, sunday_hour, "
                   "sunday_title, sunday_body, sunday_skip_booked) VALUES (:id, true, :d, true, true, false, :h, :t, 'b', true)")
            conn.execute(sa_text(add), {"id": 1, "d": 3, "h": 18, "t": "a"})
            for values, name in (({"id": 2, "d": 3, "h": 18, "t": "a"}, "ck_push_settings_one"),
                                 ({"id": 1, "d": 9, "h": 18, "t": "a"}, "ck_push_settings_days"),
                                 ({"id": 1, "d": 3, "h": 22, "t": "a"}, "ck_push_settings_hour"),
                                 ({"id": 1, "d": 3, "h": 18, "t": ""}, "ck_push_settings_words")):
                with pytest.raises(Exception, match=name), conn.begin_nested():
                    conn.execute(sa_text("DELETE FROM push_settings"))
                    conn.execute(sa_text(add), values)
            tx.rollback()


def test_the_reminder_emails_migration_and_back():
    """e5a9c3d1b746 (5.12.2026): a row staff saved before it gets the
    agreed defaults (the membership's email on, the termini's reminder on
    both ways and 7 days, tomorrow's termin email off), the termini's days
    3–14; the schema is the models'; downgrade drops the columns."""
    from alembic.autogenerate import compare_metadata

    path = pathlib.Path(__file__).resolve().parent.parent / "alembic" / "versions" / "e5a9c3d1b746_reminder_emails.py"
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mig = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mig)
    assert mig.down_revision == "d6b2f8c4e715"
    with db.engine.connect() as conn:
        with conn.begin() as tx:
            def run(step):
                with Operations.context(MigrationContext.configure(conn)):
                    step()

            run(mig.downgrade)
            assert "slots_days" not in {c["name"] for c in sa_inspect(conn).get_columns("push_settings")}
            conn.execute(sa_text("INSERT INTO push_settings (id, expiring_on, expiring_days, grace_on, termin_on, sunday_on, "
                                 "sunday_hour, sunday_title, sunday_body, sunday_skip_booked) "
                                 "VALUES (1, false, 5, true, true, false, 18, 'a', 'b', true)"))
            run(mig.upgrade)
            assert conn.execute(sa_text("SELECT expiring_on, expiring_days, expiring_email_on, slots_on, slots_email_on, "
                                        "slots_days, termin_email_on FROM push_settings")).one() == \
                (False, 5, True, True, True, 7, False)
            diffs = compare_metadata(MigrationContext.configure(conn), Base.metadata)
            assert [d for d in diffs if "push_settings" in repr(d)] == []
            for days in (2, 15):
                with pytest.raises(Exception, match="ck_push_settings_slots_days"), conn.begin_nested():
                    conn.execute(sa_text("UPDATE push_settings SET slots_days = :d"), {"d": days})
            tx.rollback()


def test_the_istekla_migration_renames_the_claims_and_back():
    """621e08e48502 (10.12.2026, the notification's internal names under
    "istekla"): every claim of "Članarina je istekla" under its old kind is
    one under p:istekla, so a member told of a cycle is not told again;
    one whose twin is there under the new kind already goes; another kind's
    claims stay; downgrade back, the same way."""
    path = pathlib.Path(__file__).resolve().parent.parent / "alembic" / "versions" / "621e08e48502_reminders_istekla.py"
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mig = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mig)
    assert (mig.revision, mig.down_revision, mig.NEW) == ("621e08e48502", "5b2e8d4c7a19", "p:istekla")
    ivan, ana = make_user("ivan@test.local"), make_user("ana@test.local")
    claims = [(ivan, mig.OLD, "grupni:2026-12-01"), (ivan, mig.OLD, "online:2026-12-01"), (ana, mig.OLD, "grupni:2026-11-20"),
              (ana, mig.NEW, "grupni:2026-11-20"), (ivan, "p:clanarina", "grupni:2026-12-01")]

    def kinds() -> list[tuple]:
        with db.session_scope() as s:
            return sorted(s.execute(select(ReminderLog.user_id, ReminderLog.kind, ReminderLog.ref)).all())

    with db.session_scope() as s:
        s.add_all(ReminderLog(user_id=u, kind=k, ref=r) for u, k, r in claims)
    with db.engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        mig.upgrade()
    assert kinds() == sorted([(ivan, mig.NEW, "grupni:2026-12-01"), (ivan, mig.NEW, "online:2026-12-01"),
                              (ana, mig.NEW, "grupni:2026-11-20"), (ivan, "p:clanarina", "grupni:2026-12-01")])
    with db.engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        mig.downgrade()
    assert kinds() == sorted([(ivan, mig.OLD, "grupni:2026-12-01"), (ivan, mig.OLD, "online:2026-12-01"),
                              (ana, mig.OLD, "grupni:2026-11-20"), (ivan, "p:clanarina", "grupni:2026-12-01")])


# ---------- a chat message's notification (10.12.2026) ----------

def test_each_chat_message_is_its_own_notification_carrying_the_unread_count(service, monkeypatch):
    """The owner: "yes one notification per message is fine", and the
    number on the installed app's icon is the unread messages. A member's
    message to every staff device: "poruka-<member>-<message>", `badge` the
    members' unread messages with it (db.staff_unread), so two members'
    are two notifications counting up, and a thread staff open lowers the
    next; a staff message to the member's devices: "poruka-<message>",
    `badge` his unread messages with it, each reply its own; read, the next
    counts from none; a message to many: each member's own, his copy's id
    in its tag, his count. The test of a message to many keeps its tag and
    carries no number; so does every reminder (tests above)."""
    monkeypatch.setattr(db, "chat_open", lambda now=None: True)
    ivan, ana, sara = make_user("ivan@test.local"), make_user("ana@test.local"), make_user("sara@test.local")
    amir = make_user("studio@test.local", is_trainer=True)
    owner = make_user("trener@test.local")
    for uid, n in ((ivan, 1), (ana, 2), (amir, 3), (owner, 4)):
        db.add_push_device(uid, address(n), UA_PUBLIC, SECRET)

    def posts(to: str) -> list[tuple]:
        got = [(m["tag"], m.get("badge")) for url, m, _ in service["posts"] if url == to]
        return got

    def ids(member: int) -> list[int]:
        return [m.id for m in db.thread(member)]

    for email in ("ivan@test.local", "ana@test.local"):
        assert client_for(email).post("/poruke", data={"tekst": "Pitanje"}, headers={"X-Chat": "1"}).json()["ok"]
    [m1], [m2] = ids(ivan), ids(ana)
    for staff_device in (address(3), address(4)):
        assert posts(staff_device) == [(f"poruka-{ivan}-{m1}", 1), (f"poruka-{ana}-{m2}", 2)]
    t = client_for("studio@test.local")
    t.get(f"/poruke/clan/{ivan}")                                            # the trainer reads Ivan's: one left
    service["posts"].clear()
    client_for("sara@test.local").post("/poruke", data={"tekst": "I ja"}, headers={"X-Chat": "1"})
    [m3] = ids(sara)
    assert posts(address(3)) == [(f"poruka-{sara}-{m3}", 2)] and db.staff_unread() == 2
    service["posts"].clear()
    for text in ("Prvi odgovor", "Drugi odgovor"):
        t.post(f"/poruke/clan/{ivan}", data={"tekst": text})
    r1, r2 = ids(ivan)[1:]
    assert posts(address(1)) == [(f"poruka-{r1}", 1), (f"poruka-{r2}", 2)]
    assert [m["url"] for _, m, _ in service["posts"]] == ["/poruke", "/poruke"]
    client_for("ivan@test.local").get("/poruke")                             # he reads them
    service["posts"].clear()
    t.post("/poruke/obavijesti", data={"tekst": "Sutra zatvoreno.", "clan": [str(ivan), str(ana)]})
    with db.session_scope() as s:
        copies = dict(s.execute(select(Message.member_id, Message.id).where(Message.broadcast_id.is_not(None))).all())
    assert posts(address(1)) == [(f"poruka-{copies[ivan]}", 1)]
    assert posts(address(2)) == [(f"poruka-{copies[ana]}", db.member_unread(ana))] and db.member_unread(ana) == 1
    service["posts"].clear()
    db.add_push_device(amir, address(5), UA_PUBLIC, SECRET)
    t.post("/poruke/obavijesti/proba", data={"tekst": "Proba"}, headers={"X-Proba": "1"})
    assert {(m["tag"], "badge" in m) for _, m, _ in service["posts"]} == {("obavijest-proba", False)}


def test_the_service_worker_sets_the_number_a_chat_message_carries():
    """sw.js in node with a navigator that has the badge's two calls: a
    message carrying a number sets it (0 clears it) beside showing itself;
    one carrying none, or not a number, touches neither; a worker whose
    browser has no such call shows the message all the same."""
    if subprocess.run(["which", "node"], capture_output=True).returncode:
        pytest.skip("no node")
    stub = """
const on = {}, shown = [], marks = [];
const self = { addEventListener: (k, f) => on[k] = f, skipWaiting() {},
  registration: { showNotification: (t, o) => { shown.push(o.tag); return Promise.resolve(); } },
  clients: { claim() {}, matchAll: () => Promise.resolve([]), openWindow: () => Promise.resolve() },
  navigator: NAV };
const location = { origin: "https://qmt.example" }, caches = {};
"""
    run = """
const waits = [];
const push = data => on.push({ data: { json: () => data }, waitUntil: p => waits.push(p) });
push({ title: "Poruka od trenera", tag: "poruka-7", badge: 3 });
push({ title: "Poruka od trenera", tag: "poruka-8", badge: 0 });
push({ title: "Sutra imaš trening", tag: "termin" });
push({ title: "Čudno", tag: "x", badge: "3" });
Promise.all(waits).then(() => console.log(JSON.stringify({ shown, badge: marks })));
"""
    with_calls = ("{ setAppBadge: n => { marks.push(['set', n]); return Promise.resolve(); }, "
                  "clearAppBadge: () => { marks.push(['clear']); return Promise.resolve(); } }")
    for nav, calls in ((with_calls, [["set", 3], ["clear"]]), ("undefined", []), ("{}", [])):
        out = subprocess.run(["node", "-e", stub.replace("NAV", nav) + SW.read_text() + run],
                             capture_output=True, text=True, timeout=30)
        assert out.returncode == 0, out.stderr
        got = json.loads(out.stdout)
        assert got == {"shown": ["poruka-7", "poruka-8", "termin", "x"], "badge": calls}, nav
