"""Reminder pass: who gets mailed, exactly once per occasion, retried on failure.
Since 29.11.2026 by the Zagreb clock (reminders.run_once's `now`, given here):
nothing from 21:00 to 08:00, the membership mails from 09:00, tomorrow's
termini from 17:00; the passes below that test who is mailed run at 18:00
today (evening), when both kinds go. Since 5.12.2026 tomorrow's termin email
is staff's to switch on (off by default; db.push_settings): the outbox below
switches it on, the members here have no device (a member with one gets the
notification in its place: test_push.py)."""

from __future__ import annotations

import os
from datetime import date, datetime, time, timedelta

os.environ["DATABASE_URL"] = "postgresql+psycopg:///qmt_test"
os.environ["ALLOWED_EMAILS"] = "ivan@test.local,ana@test.local"
os.environ["OWNER_EMAIL"] = "trener@test.local"

import pytest

from qmt import auth, config, db, reminders
from qmt.models import Base, Booking, Membership, User


@pytest.fixture(autouse=True)
def clean_db():
    Base.metadata.drop_all(db.engine)
    Base.metadata.create_all(db.engine)
    yield


@pytest.fixture
def outbox(monkeypatch):
    """Email capture: enabled mailer whose sends can be told to fail; the
    termin email switched on."""
    sent = {"clanarina": [], "termin": [], "fail": False}
    monkeypatch.setattr(config, "email_enabled", lambda: True)
    db.set_push_settings({**vars(db.PUSH_SETTINGS_DEFAULT), "termin_email_on": True}, None)

    def fake_membership(to, plan_label, dospijece, *, plan, next_payment, name=None, sex=None):
        if sent["fail"]:
            return False
        sent["clanarina"].append((to, plan_label, dospijece))
        sent.setdefault("clanarina_plan", []).append((plan, next_payment))
        sent.setdefault("names", []).append((name, sex))
        return True

    def fake_termin(to, termini, name=None, sex=None):
        if sent["fail"]:
            return False
        sent["termin"].append((to, termini))
        sent.setdefault("names", []).append((name, sex))
        return True

    monkeypatch.setattr(reminders.mailer, "send_membership_reminder", fake_membership)
    monkeypatch.setattr(reminders.mailer, "send_termin_reminder", fake_termin)
    return sent


def make_user(email: str) -> int:
    u = db.create_user(email, email.split("@")[0], auth.hash_password("lozinka123"))
    db.mark_email_verified(email)
    return u.id


def expiring_membership(uid: int, plan: str = "grupni", days_to_dospijece: int = 2) -> None:
    """A plan whose dospijeće is `days_to_dospijece` days away."""
    db.record_payment(uid, plan)
    with db.session_scope() as s:
        m = s.query(Membership).filter_by(user_id=uid, plan=plan).one()
        m.next_payment = config.today() + timedelta(
            days=days_to_dospijece - Membership.GRACE_DAYS)


def session_tomorrow(hour: int = 18) -> int:
    at = datetime.combine(config.today() + timedelta(days=1),
                          datetime.min.time(), tzinfo=config.TZ).replace(hour=hour)
    return db.add_oneoff_session("Grupni trening", at, 60, 8, None)


def at(hour: int, minute: int = 0) -> datetime:
    """Today at that Zagreb hour: a pass's clock."""
    return datetime.combine(config.today(), time(hour, minute), tzinfo=config.TZ)


def evening() -> datetime:
    """18:00 today: a pass at which both kinds go."""
    return at(18)


def test_membership_reminder_once_per_cycle(outbox):
    ivan = make_user("ivan@test.local")
    expiring_membership(ivan, days_to_dospijece=2)

    assert reminders.run_once(evening())["clanarina"] == 1
    assert outbox["clanarina"][0][0] == "ivan@test.local"
    assert outbox["names"] == [("ivan", None)]                       # his first name for "Bok, …!" (5.12.2026)
    assert reminders.run_once(evening())["clanarina"] == 0          # same cycle: silent

    # a new uplata starts a new cycle — when IT nears dospijeće, remind again
    db.record_payment(ivan, "grupni")
    with db.session_scope() as s:
        m = s.query(Membership).filter_by(user_id=ivan, plan="grupni").one()
        m.next_payment = config.today() - timedelta(days=Membership.GRACE_DAYS - 1)
    assert reminders.run_once(evening())["clanarina"] == 1


def test_tomorrows_termin_email_is_off_until_staff_switch_it_on(outbox):
    """5.12.2026 (the owner: "I feel like that will be too much spam"):
    with staff's settings as they come, "Sutra imaš trening" goes by email
    to nobody, nor is it claimed; the membership's email goes."""
    ivan = make_user("ivan@test.local")
    expiring_membership(ivan)
    sid = session_tomorrow()
    with db.session_scope() as s:
        s.add(Booking(user_id=ivan, session_id=sid))
        s.query(db.PushSettings).delete()
    assert db.push_settings().termin_email_on is False
    assert reminders.run_once(evening()) == {"clanarina": 1, "termin": 0, "push": 0, "failed": 0}
    db.set_push_settings({**vars(db.PUSH_SETTINGS_DEFAULT), "termin_email_on": True}, None)
    assert reminders.run_once(evening()) == {"clanarina": 0, "termin": 1, "push": 0, "failed": 0}


def test_each_email_goes_only_while_staff_have_it_on_and_its_days_are_staff_s(outbox):
    """The membership's email off: none, nothing claimed; on again it goes.
    Its days are the notification's (staff's, 3 by default): due in 2
    days, with 1 none yet."""
    ivan = make_user("ivan@test.local")
    expiring_membership(ivan)
    off = {**vars(db.PUSH_SETTINGS_DEFAULT), "expiring_email_on": False, "termin_email_on": True}
    db.set_push_settings(off, None)
    assert reminders.run_once(evening())["clanarina"] == 0
    db.set_push_settings({**off, "expiring_email_on": True, "expiring_days": 1}, None)
    assert reminders.run_once(evening())["clanarina"] == 0
    db.set_push_settings({**off, "expiring_email_on": True, "expiring_days": 2}, None)
    assert reminders.run_once(evening())["clanarina"] == 1


def test_a_payment_day_after_kraj_is_reminded_by_its_own_dospijece_once(outbox):
    """9.12.2026 ("Sljedeća uplata" after Kraj, db.set_pay_day): the
    membership's reminder goes by dospijeće a week after the payment day
    (db.memberships_expiring, a statement); by Kraj alone the plan lapsed a
    week ago and nothing would go. The email's other date is Kraj since
    15.12.2026 (where the membership was valid until and where an uplata
    extends it from: db.next_cycle), its payment day until then. Its ref
    stays the cycle's Kraj, so the payment day moved after the reminder went
    sends no second one."""
    ivan = make_user("ivan@test.local")
    db.record_payment(ivan, "grupni")
    today = config.today()
    kraj = today - timedelta(days=15)
    with db.session_scope() as s:
        s.query(Membership).filter_by(user_id=ivan, plan="grupni").one().next_payment = kraj
    assert db.memberships_expiring(3) == [] and reminders.run_once(evening())["clanarina"] == 0
    pay = kraj + timedelta(days=10)                         # dospijeće in 2 days
    db.set_pay_day(ivan, "grupni", pay)
    assert [u.id for u, _ in db.memberships_expiring(3)] == [ivan] and db.memberships_expiring(1) == []
    assert reminders.run_once(evening())["clanarina"] == 1
    assert outbox["clanarina"] == [("ivan@test.local", "Grupni trening", pay + timedelta(days=Membership.GRACE_DAYS))]
    assert outbox["clanarina_plan"] == [("grupni", kraj)]
    db.set_pay_day(ivan, "grupni", pay + timedelta(days=1))   # moved after it went: the same cycle
    assert [u.id for u, _ in db.memberships_expiring(3)] == [ivan]
    assert reminders.run_once(evening())["clanarina"] == 0


def test_membership_outside_window_is_silent(outbox):
    ivan = make_user("ivan@test.local")
    expiring_membership(ivan, days_to_dospijece=15)        # far away
    ana = make_user("ana@test.local")
    expiring_membership(ana, days_to_dospijece=-2)         # already lapsed
    assert reminders.run_once(evening())["clanarina"] == 0


def test_termin_reminder_day_before_once(outbox):
    ivan = make_user("ivan@test.local")
    s1 = session_tomorrow(18)
    with db.session_scope() as s:
        s.add(Booking(user_id=ivan, session_id=s1))

    assert reminders.run_once(evening())["termin"] == 1
    to, termini = outbox["termin"][0]
    assert to == "ivan@test.local" and len(termini) == 1
    assert "Grupni trening" in termini[0][0]
    assert reminders.run_once(evening())["termin"] == 0             # not twice

    # a second booking made AFTER the first pass still gets reminded
    s2 = session_tomorrow(19)
    with db.session_scope() as s:
        s.add(Booking(user_id=ivan, session_id=s2))
    assert reminders.run_once(evening())["termin"] == 1
    assert len(outbox["termin"][1][1]) == 1                # only the new one


def test_canceled_session_not_reminded(outbox):
    ivan = make_user("ivan@test.local")
    sid = session_tomorrow()
    with db.session_scope() as s:
        s.add(Booking(user_id=ivan, session_id=sid))
    db.set_session_canceled(sid, True)
    assert reminders.run_once(evening())["termin"] == 0


def test_failed_send_is_retried(outbox):
    ivan = make_user("ivan@test.local")
    expiring_membership(ivan)
    outbox["fail"] = True
    assert reminders.run_once(evening()) == {"clanarina": 0, "termin": 0, "push": 0, "failed": 1}
    outbox["fail"] = False
    assert reminders.run_once(evening())["clanarina"] == 1          # claim was released


def test_disabled_mailer_claims_nothing(outbox, monkeypatch):
    monkeypatch.setattr(config, "email_enabled", lambda: False)
    ivan = make_user("ivan@test.local")
    expiring_membership(ivan)
    assert reminders.run_once(evening()) == {"clanarina": 0, "termin": 0, "push": 0, "failed": 0}
    # nothing was claimed, so enabling email later still sends
    monkeypatch.setattr(config, "email_enabled", lambda: True)
    assert reminders.run_once(evening())["clanarina"] == 1


def test_a_send_the_network_fails_is_a_failed_send_and_the_pass_goes_on(monkeypatch):
    """mailer._send (29.11.2026): a timeout or a network error (httpx
    raises) is a failed send, False, never an exception (it was a 500 on
    /forgot, /signup and an unverified login): a reminder pass releases the
    claim and goes on to the next member, whose mail goes; the next pass
    tries the first again."""
    import httpx

    from qmt import mailer
    monkeypatch.setattr(config, "email_enabled", lambda: True)
    sent, down = [], {"ivan@test.local"}

    def post(url, **kwargs):
        to = kwargs["json"]["to"][0]
        assert kwargs["json"]["reply_to"] == "qualitymovementtraining@gmail.com"   # 5.12.2026: replies to the studio
        if to in down:
            raise httpx.ConnectTimeout("timed out")
        sent.append(to)
        return httpx.Response(200)

    monkeypatch.setattr(httpx, "post", post)
    assert mailer._send("ivan@test.local", "Naslov", "<p>x</p>") is False
    assert mailer.send_password_reset_email("ivan@test.local", "https://x/reset") is False   # /forgot's failure path

    ivan, ana = make_user("ivan@test.local"), make_user("ana@test.local")
    expiring_membership(ivan)
    expiring_membership(ana)
    assert reminders.run_once(evening()) == {"clanarina": 1, "termin": 0, "push": 0, "failed": 1}
    assert sent == ["ana@test.local"]
    down.clear()                                           # the network back: his claim was released
    assert reminders.run_once(evening()) == {"clanarina": 1, "termin": 0, "push": 0, "failed": 0}
    assert sent == ["ana@test.local", "ivan@test.local"]


def test_the_membership_mail_says_what_stops_and_counts_from_the_next_payment(monkeypatch):
    """The membership reminder (29.11.2026, the code check: it said an
    uplata extends the plan "od dospijeća" and told an online or a prehrana
    member that his bookings stop): an uplata extends it by a month from
    Kraj, said with its date (db.next_cycle's rule); after dospijeće a plan
    that books termini stops its bookings, the online plan its online
    trainings, prehrana says nothing of it. Since 15.12.2026 in the member's
    words for the three dates (the owner: "the 'kraj clanarine' should be
    the date when the subscription ends, not when the end of grace period
    ends"): "Uplata članarine", the membership "vrijedila je do" Kraj, the
    payment "najkasnije do" dospijeće, the preheader the notification's
    line; "Članarina uskoro ističe", "vrijedi do" dospijeće and "od datuma
    sljedeće uplate" until then. Its other words as they were."""
    from qmt import mailer
    html = []
    monkeypatch.setattr(mailer, "_send", lambda to, subject, body, text=None: html.append((subject, " ".join(body.split()))) or True)
    due, nxt = date(2026, 12, 8), date(2026, 12, 1)
    for plan, label in (("grupni", "Grupni trening"), ("online", "Online trening"), ("prehrana", "Prehrana")):
        assert mailer.send_membership_reminder("ivan@test.local", label, due, plan=plan, next_payment=nxt)
    (s1, grupni), (s2, online), (s3, prehrana) = html
    assert (s1, s2, s3) == ("Uplata članarine — Grupni trening", "Uplata članarine — Online trening",
                            "Uplata članarine — Prehrana")
    said = ("> Tvoja članarina <strong>{}</strong> vrijedila je do <strong>1.12.2026.</strong> Uplatu obavi najkasnije "
            "do <strong>8.12.2026.</strong>{} </p>")
    assert said.format("Grupni trening", " — nakon toga rezervacije za taj tip termina više ne prolaze.") in grupni
    assert said.format("Online trening", " — nakon toga pristup online treninzima prestaje.") in online
    assert said.format("Prehrana", ".") in prehrana and "nakon toga" not in prehrana
    assert "Grupni trening: uplati najkasnije do 8.12.2026." in grupni                 # the preheader
    for body in (grupni, online, prehrana):
        assert "gotovin" not in body and "kartic" not in body           # no cash, no card (30.11.2026)
        assert "od dospijeća" not in body and "u dvorani" not in body and "/cjenik" not in body
        assert "vrijedi do" not in body and "uskoro ističe" not in body
        assert "<title> Uplata članarine </title>" in body                           # its heading's words
    # a plan paid to the account leads to its payment window (30.11.2026)
    assert "Uplata na račun produžuje članarinu za mjesec dana od 1.12.2026." in grupni
    assert "/uplata/grupni" in grupni and "Podaci za uplatu" in grupni
    for body in (online, prehrana):
        assert "Uplata produžuje članarinu za mjesec dana od 1.12.2026." in body
        assert "/moja-clanarina" in body and "/uplata/" not in body


def test_a_pass_hands_the_mail_its_plan_and_next_payment(outbox):
    """A reminder pass gives the mailer the plan's key and its next payment
    (29.11.2026), the two the email's sentences need."""
    ivan = make_user("ivan@test.local")
    expiring_membership(ivan, plan="online")
    assert reminders.run_once(evening())["clanarina"] == 1
    m = db.memberships_for(ivan)[0]
    assert outbox["clanarina_plan"] == [("online", m.next_payment)]


def test_the_termin_reminder_escapes_its_title(monkeypatch):
    """The day-before email puts the termin's title, the trainer's text, in
    its HTML escaped (29.11.2026): "Pilates & <core>" reads as typed and
    makes no tag."""
    from qmt import mailer
    sent = []
    monkeypatch.setattr(mailer, "_send", lambda to, subject, html, text=None: sent.append((html, text)) or True)
    assert mailer.send_termin_reminder("ivan@test.local", [("Pilates & <core>", "pon 8.9. 18:00")])
    (html, text), = sent
    assert "Pilates &amp; &lt;core&gt;" in html and "<core>" not in html
    assert "\npon 8.9. 18:00 Pilates & <core>\n" in text                    # the plain copy: as typed


def test_every_email_is_one_layout_with_a_plain_copy(monkeypatch):
    """5.12.2026 (the owner: "With a QMT logo, a friendly form saying Bok
    "name""): the logo, the kicker, the greeting by the first name, one
    button, the studio's line; a plain-text copy of the same words beside
    it, its link written out; the reply goes to the studio."""
    import httpx

    from qmt import mailer
    monkeypatch.setattr(config, "email_enabled", lambda: True)
    posted = []
    monkeypatch.setattr(httpx, "post", lambda url, **kw: posted.append(kw["json"]) or httpx.Response(200))
    assert mailer.send_slots_reminder("ivan@test.local", "Reformer", 2, date(2026, 12, 9), name="Ivan Horvat", sex="m")
    (mail,) = posted
    html, text = mail["html"], mail["text"]
    assert f'src="{config.PUBLIC_BASE_URL}/static/logo.png"' in html and ">Termini<" in html
    assert "Bok, Ivan!" in html and f'href="{config.PUBLIC_BASE_URL}/raspored"' in html and ">Otvori raspored<" in html
    assert "Virovska ulica 1, 10040 Zagreb" in html and mail["reply_to"] == config.EMAIL_REPLY_TO
    assert text.startswith("TERMINI USKORO ISTJEČU\n\nBok, Ivan!\n\nNeiskorišteno: 2 termina (Reformer), do 9.12.2026.")
    assert f"Otvori raspored: {config.PUBLIC_BASE_URL}/raspored" in text and "<" not in text


# ---------- the hours (29.11.2026, the owner's decision) ----------

def _both_due() -> tuple[int, int]:
    """ivan with a membership due in 2 days and a termin tomorrow at 18:00
    (each a mail when its hour allows): (his id, the termin's)."""
    ivan = make_user("ivan@test.local")
    expiring_membership(ivan)
    sid = session_tomorrow(18)
    with db.session_scope() as s:
        s.add(Booking(user_id=ivan, session_id=sid))
    return ivan, sid


def test_nothing_goes_from_nine_in_the_evening_to_eight_in_the_morning(outbox):
    """From QUIET_FROM (21:00) to QUIET_UNTIL (08:00) nothing is sent at
    all, nor claimed: at 21:00, 02:00 and 07:59 a pass sends none, and the
    next pass at 18:00 sends both."""
    _both_due()
    assert (reminders.QUIET_FROM, reminders.QUIET_UNTIL) == (21, 8)
    for when in (at(21), at(2), at(7, 59), at(23, 59), at(0)):
        assert reminders.run_once(when) == {"clanarina": 0, "termin": 0, "push": 0, "failed": 0}, when
    assert outbox["clanarina"] == outbox["termin"] == []
    assert reminders.run_once(evening()) == {"clanarina": 1, "termin": 1, "push": 0, "failed": 0}


def test_the_membership_mails_go_from_nine(outbox):
    """The membership's "dospijeva" goes from MEMBERSHIP_FROM (09:00): not
    at 08:30, at 09:00; the termin not before 17:00 (the morning's pass
    sends no "tomorrow" for the day after)."""
    _both_due()
    assert reminders.MEMBERSHIP_FROM == 9
    assert reminders.run_once(at(8, 30)) == {"clanarina": 0, "termin": 0, "push": 0, "failed": 0}
    assert reminders.run_once(at(9)) == {"clanarina": 1, "termin": 0, "push": 0, "failed": 0}
    assert reminders.run_once(at(12)) == {"clanarina": 0, "termin": 0, "push": 0, "failed": 0}       # once, as ever


def test_tomorrows_termini_go_from_five_and_a_late_evening_booking_is_reminded(outbox):
    """"Sutra imaš trening" for tomorrow's termini from TERMIN_FROM (17:00):
    not at 16:59, at 17:00 and at 20:59; a booking for tomorrow made at
    20:30 is reminded by the 20:59 pass, the same evening; one made at
    21:10 by none (the night is quiet, and tomorrow morning's pass has no
    "tomorrow" for it)."""
    ivan, first = _both_due()
    assert reminders.TERMIN_FROM == 17
    assert reminders.run_once(at(16, 59))["termin"] == 0
    assert reminders.run_once(at(17))["termin"] == 1 and len(outbox["termin"]) == 1
    late = session_tomorrow(19)                                    # booked at 20:30
    with db.session_scope() as s:
        s.add(Booking(user_id=ivan, session_id=late))
    assert reminders.run_once(at(20, 59))["termin"] == 1
    assert [len(t) for _, t in outbox["termin"]] == [1, 1]          # the first one not again
    later = session_tomorrow(20)                                   # booked at 21:10
    with db.session_scope() as s:
        s.add(Booking(user_id=ivan, session_id=later))
    assert reminders.run_once(at(21, 10))["termin"] == 0
    for hour in (0, 3, 7, 8, 12, 16):                              # tomorrow's passes: no "tomorrow" for it
        assert reminders.run_once(at(hour) + timedelta(days=1))["termin"] == 0


def test_a_forced_pass_sends_whatever_the_hour_and_the_loop_ticks_hourly(outbox):
    """scripts/send_reminders.py forces a pass (force=True): at 03:00 both
    go. The app's loop runs a pass every hour (reminders.TICK_SECONDS),
    the script a forced one."""
    _both_due()
    assert reminders.run_once(at(3)) == {"clanarina": 0, "termin": 0, "push": 0, "failed": 0}
    assert reminders.run_once(at(3), force=True) == {"clanarina": 1, "termin": 1, "push": 0, "failed": 0}
    assert reminders.TICK_SECONDS == 3600
    from pathlib import Path

    from qmt.web import app as web
    assert "await asyncio.sleep(reminders.TICK_SECONDS)" in Path(web.__file__).read_text()
    script = (Path(__file__).parents[1] / "scripts" / "send_reminders.py").read_text()
    assert "print(reminders.run_once(force=True))" in script
