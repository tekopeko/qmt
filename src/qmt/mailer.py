"""Transactional email via Resend — the only file that talks to it (lazy httpx).

Every sender returns False when no API key is configured, so callers fall back
to showing the link on-page (dev only — app.py refuses that path in prod).
"""

from __future__ import annotations

from . import config, grammar


def _send(to: str, subject: str, html: str) -> bool:
    """One email through Resend; True when it took it. A timeout or a
    network error is a failed send too (29.11.2026: it raised, a 500 on
    /forgot, /signup and an unverified login, and in the reminders a claim
    kept and the pass stopped), so every caller's failure path runs.
    A reply goes to the studio's inbox (5.12.2026, the move to
    qmtraining.eu: the sending domain has no inbox of its own)."""
    if not config.email_enabled():
        return False
    import httpx

    try:
        r = httpx.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {config.RESEND_API_KEY}"},
            json={"from": config.EMAIL_FROM, "to": [to], "subject": subject, "html": html,
                  "reply_to": config.EMAIL_REPLY_TO},
            timeout=15,
        )
    except httpx.HTTPError as e:
        print(f"[mail] the send failed: {type(e).__name__}")
        return False
    return r.status_code in (200, 201)


def _button(url: str, label: str) -> str:
    # an email reads no CSS variable: base.html's --accent-fill as a hex
    return (f'<a href="{url}" style="display:inline-block;background:#c8403a;color:#fff;'
            f'padding:12px 22px;border-radius:10px;text-decoration:none;font-weight:600">{label}</a>')


def send_verification_email(to: str, link: str) -> bool:
    return _send(to, "Potvrdi svoj QMT račun", f"""
      <div style="font-family:sans-serif;max-width:480px">
        <h2>Quality Movement Training</h2>
        <p>Bok! Potvrdi da je ovo tvoja adresa i račun je spreman:</p>
        <p>{_button(link, "Potvrdi email")}</p>
        <p style="color:#777;font-size:13px">Link vrijedi 24 sata. Ako se nisi ti
        registrirao/la, slobodno ignoriraj ovu poruku.</p>
      </div>""")


def send_new_user_notice(owner_email: str, new_email: str, full_name: str | None) -> bool:
    """Tell the owner a new user just VERIFIED (mojimakrosi's pattern — sign-up
    alone can be a bot row that never opens its inbox)."""
    import html as _html

    # Escaped: name and email are attacker-controlled and land in the owner's
    # mail client as HTML.
    who = _html.escape(f"{full_name} <{new_email}>" if full_name else new_email)
    return _send(owner_email, "Novi korisnik — QMT", f"""
      <div style="font-family:sans-serif;max-width:480px">
        <h2>Quality Movement Training</h2>
        <p>Novi korisnik je potvrdio račun:</p>
        <p style="font-size:16px;font-weight:700">{who}</p>
        <p style="color:#777;font-size:13px">Članarinu mu dodijeli na stranici Članarine.</p>
      </div>""")


def send_account_changed(owner_email: str, who: str, before: str, now: str) -> bool:
    """Tell the owner the account members pay to was changed (30.11.2026):
    whoever gets into a staff account could send their money to himself, and
    nobody would see it on the page. Never the whole IBAN in an email: its
    last four digits."""
    import html as _html

    last = lambda iban: f"…{iban[-4:]}" if iban else "nema"                # noqa: E731
    return _send(owner_email, "Promijenjen je račun za uplate — QMT", f"""
      <div style="font-family:sans-serif;max-width:480px">
        <h2>Quality Movement Training</h2>
        <p>Račun na koji članovi uplaćuju je promijenjen: <strong>{last(before)}</strong> → <strong>{last(now)}</strong>.</p>
        <p>Promijenio/la: <strong>{_html.escape(who)}</strong></p>
        <p style="color:#777;font-size:13px">Ako ovo nije dogovoreno, provjeri podatke za uplatu odmah
        i promijeni lozinku tog računa.</p>
      </div>""")


def send_password_reset_email(to: str, link: str, sex: str | None = None) -> bool:
    """The reset link. Its "tražio/la" as the account's sex reads it (27.11.2026,
    grammar.gendered: User.sex, None for not said, the text as it was); the
    verification email stays as it is, its reader has said nothing yet."""
    return _send(to, "Nova lozinka za QMT", grammar.gendered(f"""
      <div style="font-family:sans-serif;max-width:480px">
        <h2>Quality Movement Training</h2>
        <p>Zatražena je promjena lozinke za tvoj račun:</p>
        <p>{_button(link, "Postavi novu lozinku")}</p>
        <p style="color:#777;font-size:13px">Link vrijedi 1 sat i može se iskoristiti
        jednom. Ako nisi ti tražio/la promjenu, ignoriraj poruku — lozinka ostaje ista.</p>
      </div>""", sex))


def send_membership_reminder(to: str, plan_label: str, dospijece, *, plan: str, next_payment) -> bool:
    """Dospijeće is close: say when, and what stops working after it. Since
    29.11.2026 what stops is the plan's (`plan`, its key): a plan that books
    termini (models.SESSION_KINDS) its bookings, the online plan the online
    trainings, prehrana nothing said; and an uplata extends the membership
    by a month from the date of the next payment (`next_payment`, the rule
    db.next_cycle follows), said with its date, not "od dospijeća", which
    is a week after it."""
    from .models import PAY_PLANS, SESSION_KINDS

    # a plan paid to the account leads to its payment window (30.11.2026)
    paid = plan in PAY_PLANS
    where = f"/uplata/{plan}" if paid else "/moja-clanarina"
    when = dospijece.strftime("%-d.%-m.%Y.")
    if plan in SESSION_KINDS:
        stops = " — nakon toga rezervacije za taj tip termina više ne prolaze"
    elif plan == "online":
        stops = " — nakon toga pristup online treninzima prestaje"
    else:
        stops = ""
    return _send(to, f"Članarina uskoro ističe — {plan_label}", f"""
      <div style="font-family:sans-serif;max-width:480px">
        <h2>Quality Movement Training</h2>
        <p>Tvoja članarina <strong>{plan_label}</strong> vrijedi do
        <strong>{when}</strong>{stops}.</p>
        <p>{_button(config.PUBLIC_BASE_URL + where, "Podaci za uplatu" if paid else "Moja članarina")}</p>
        <p style="color:#777;font-size:13px">Uplata {"na račun " if paid else ""}produžuje
        članarinu za mjesec dana od datuma sljedeće uplate
        ({next_payment.strftime("%-d.%-m.%Y.")}).</p>
      </div>""")


def send_slots_reminder(to: str, plan_label: str, n: int, until) -> bool:
    """Bought termini end unused soon (30.11.2026: each uplata's last a
    month): how many, of which plan, their last day."""
    from .models import plural

    what = f"{n} {plural(n, 'termin', 'termina', 'termina')}"
    return _send(to, f"Termini uskoro istječu — {plan_label}", f"""
      <div style="font-family:sans-serif;max-width:480px">
        <h2>Quality Movement Training</h2>
        <p>Neiskorišteno: <strong>{what}</strong> ({plan_label}), do <strong>{until:%-d.%-m.%Y.}</strong>
        Nakon tog dana ih više ne možeš rezervirati.</p>
        <p>{_button(config.PUBLIC_BASE_URL + "/raspored", "Otvori raspored")}</p>
        <p style="color:#777;font-size:13px">Ne stigneš ih iskoristiti? Javi se treneru prije tog dana.</p>
      </div>""")


def send_termin_reminder(to: str, termini: list[tuple[str, str]]) -> bool:
    """Day-before nudge: (title, "pon 8.9. 18:00") pairs, one mail per client.
    The title escaped (29.11.2026): the trainer's text, "Pilates & <core>",
    lands in the member's mail client as HTML."""
    import html as _html

    rows = "".join(
        f'<tr><td style="padding:4px 14px 4px 0;font-weight:700;white-space:nowrap">{when}</td>'
        f"<td style=\"padding:4px 0\">{_html.escape(title)}</td></tr>"
        for title, when in termini)
    plural = "termin" if len(termini) == 1 else "termine"
    return _send(to, "Podsjetnik — sutra imaš trening", f"""
      <div style="font-family:sans-serif;max-width:480px">
        <h2>Quality Movement Training</h2>
        <p>Sutra imaš rezerviran {plural}:</p>
        <table style="border-collapse:collapse;font-size:15px">{rows}</table>
        <p style="margin-top:14px">{_button(config.PUBLIC_BASE_URL + "/raspored", "Otvori raspored")}</p>
        <p style="color:#777;font-size:13px">Ne stigneš? Otkaži u rasporedu
        najkasnije {config.CANCEL_CUTOFF_HOURS} h prije termina.</p>
      </div>""")
