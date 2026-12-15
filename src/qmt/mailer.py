"""Transactional email via Resend — the only file that talks to it (lazy httpx).

Every sender returns False when no API key is configured, so callers fall back
to showing the link on-page (dev only — app.py refuses that path in prod).

Since 5.12.2026 every email is one layout (_page; the owner: "Can we also
redesign/make the login and general email nicer? With a QMT logo, a friendly
form saying Bok "name", dobrodošao!"): the logo over a white card in the
app's light look, a kicker and a heading, "Bok, Ivan!" by the reader's first
name ("Bok!" without one), the text, one button, a note under a rule, the
studio's line under the card. Tables and inline styles, as mail clients
need, and a plain-text copy beside it (_text). A reader's name and every
other value someone typed are escaped: they land in a mail client as HTML.
"""

from __future__ import annotations

import html as _html
import re

from . import config, grammar

# the email's colours: none can read a CSS variable, so the tokens' values
# (base.html's light theme, the designer's since 7.12.2026: the Carmine's
# button; since her second round the same day a white ground and a white
# card in the logo's grey edge; tests/test_colours.py holds each to its token)
RED = "#a62c37"           # the button's fill: --accent-fill
RED_TEXT = "#8a2330"      # the kicker: --accent
INK, MUTED = "#1f1f1f", "#555555"
GROUND, CARD, INSET, LINE, EDGE = "#ffffff", "#ffffff", "#f0f0f0", "#d4d4d4", "#666666"
# the card's soft shadow: the light theme's --shadow
SHADOW = "0 1px 2px rgba(0,0,0,.10),0 8px 24px rgba(0,0,0,.12)"
FONT = "Inter,Arial,Helvetica,sans-serif"


def _send(to: str, subject: str, html: str, text: str | None = None) -> bool:
    """One email through Resend; True when it took it. A timeout or a
    network error is a failed send too (29.11.2026: it raised, a 500 on
    /forgot, /signup and an unverified login, and in the reminders a claim
    kept and the pass stopped), so every caller's failure path runs.
    A reply goes to the studio's inbox (5.12.2026, the move to
    qmtraining.eu: the sending domain has no inbox of its own). `text`, the
    plain copy (_text of the same parts), goes beside the HTML when given."""
    if not config.email_enabled():
        return False
    import httpx

    payload = {"from": config.EMAIL_FROM, "to": [to], "subject": subject, "html": html,
               "reply_to": config.EMAIL_REPLY_TO}
    if text:
        payload["text"] = text
    try:
        r = httpx.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {config.RESEND_API_KEY}"},
            json=payload,
            timeout=15,
        )
    except httpx.HTTPError as e:
        print(f"[mail] the send failed: {type(e).__name__}")
        return False
    return r.status_code in (200, 201)


FIRST_MAX = 30                   # the longest first name a greeting says


def _first(name: str | None) -> str | None:
    """A reader's first name as typed (no case of it: "Bok, Ivan!"), or None.
    Since 6.12.2026 (the second security review: anyone signs up with any
    name, a web address too, and a properly signed QMT email put it in
    front of someone else's inbox) only a name's first word of at most
    FIRST_MAX (30) characters that is letters alone (str.isalpha), a "-",
    "'" or (since the same day's second batch) "’", the apostrophe a phone
    types, between two of them ("Ana-Marija", "D'Ana", "O’Neil"); anything
    else is None, and the email says "Bok!"."""
    parts = (name or "").split()
    word = parts[0] if parts else ""
    if not word or len(word) > FIRST_MAX:
        return None
    for i, ch in enumerate(word):
        if not (ch.isalpha() or (ch in "-'’" and 0 < i < len(word) - 1
                                 and word[i - 1].isalpha() and word[i + 1].isalpha())):
            return None
    return word


def _p(text: str) -> str:
    """A paragraph of the email's text (its HTML as given: callers escape).
    The text between line breaks, as every text of _page: a slash form is a
    word between spaces (grammar.gendered), the first of a paragraph too."""
    return f'<p style="margin:0 0 12px;font:16px/1.6 {FONT};color:{INK}">\n{text}\n</p>'


def _button(url: str, label: str) -> str:
    """The email's one button: the app's pill in its red, a table so every
    client draws it."""
    return (f'<table role="presentation" cellpadding="0" cellspacing="0" style="margin:20px 0 6px"><tr>'
            f'<td style="border-radius:999px;background:{RED}">'
            f'<a href="{url}" style="display:inline-block;padding:14px 28px;border-radius:999px;background:{RED};'
            f'color:#ffffff;font:700 16px/1.2 {FONT};text-decoration:none">{label}</a></td></tr></table>')


def _page(*, kicker: str, heading: str, name: str | None, body: str, link: tuple[str, str] | None = None,
          note: str = "", preheader: str = "") -> str:
    """The one layout (the module's docstring): `body` paragraphs (_p),
    `link` (its address, its label) the button, `note` the small print."""
    first = _first(name)
    hello = f"Bok, {_html.escape(first)}!" if first else "Bok!"
    base = config.PUBLIC_BASE_URL
    cta = _button(*link) if link else ""
    small = (f'<p style="margin:18px 0 0;padding-top:16px;border-top:1px solid {LINE};font:14px/1.55 {FONT};'
             f'color:{MUTED}">\n{note}\n</p>') if note else ""
    return f"""<!doctype html><html lang="hr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<meta name="color-scheme" content="light only"><title>
{_html.escape(heading)}
</title></head>
<body style="margin:0;padding:0;background-color:{GROUND}">
<div style="display:none;max-height:0;overflow:hidden;opacity:0">
{preheader}
</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background-color:{GROUND}"><tr><td align="center" style="padding:28px 14px 34px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:560px">
<tr><td align="center" style="padding:0 0 18px"><a href="{base}"><img src="{base}/static/logo.png" width="68" height="68" alt="QMT"
 style="display:block;border:0;border-radius:50%;background-color:{CARD}"></a></td></tr>
<tr><td style="background-color:{CARD};border:2px solid {EDGE};border-radius:20px;box-shadow:{SHADOW};padding:30px 28px 28px">
<p style="margin:0 0 6px;font:700 12px/1.4 {FONT};letter-spacing:.12em;text-transform:uppercase;color:{RED_TEXT}">{kicker}</p>
<h1 style="margin:0 0 18px;font:italic 700 26px/1.15 'PT Sans',Arial,sans-serif;text-transform:uppercase;color:{INK}">
{heading}
</h1>
<p style="margin:0 0 12px;font:700 17px/1.5 {FONT};color:{INK}">{hello}</p>
{body}{cta}{small}
</td></tr>
<tr><td align="center" style="padding:20px 12px 0;font:12px/1.7 {FONT};color:{MUTED}">
Quality Movement Training · Virovska ulica 1, 10040 Zagreb<br>
Pitanje? Samo odgovori na ovaj email. · <a href="{base}" style="color:{MUTED}">{base.split("//", 1)[-1]}</a></td></tr>
</table></td></tr></table></body></html>"""


def _plain(html: str) -> str:
    """HTML as plain text: a paragraph a block, a table row a line, the tags
    gone, the entities read, the spaces of a line one."""
    text = re.sub(r"</tr>", "\n", re.sub(r"</p>", "\n\n", html))
    text = _html.unescape(re.sub(r"<[^>]+>", "", text)).replace("\xa0", " ")
    lines = "\n".join(" ".join(line.split()) for line in text.split("\n"))
    return re.sub(r"\n{3,}", "\n\n", lines).strip()


def _text(*, heading: str, name: str | None, body: str, link: tuple[str, str] | None = None, note: str = "") -> str:
    """The same email as plain text (_plain)."""
    plain = _plain
    first = _first(name)
    parts = [heading.upper(), "", f"Bok, {first}!" if first else "Bok!", "", plain(body)]
    if link:
        parts += ["", f"{link[1]}: {link[0]}"]
    if note:
        parts += ["", plain(note)]
    parts += ["", "—", "Quality Movement Training · Virovska ulica 1, 10040 Zagreb",
              "Pitanje? Samo odgovori na ovaj email."]
    return "\n".join(parts)


def _mail(to: str, subject: str, sex: str | None = None, **parts) -> bool:
    """Send `parts` (_page's) as the layout and its plain copy, the slash
    forms read as the reader's sex (grammar.gendered; None: as written)."""
    text_parts = {k: v for k, v in parts.items() if k in ("heading", "name", "body", "link", "note")}
    return _send(to, grammar.gendered(subject, sex), grammar.gendered(_page(**parts), sex),
                 grammar.gendered(_text(**text_parts), sex))


def send_verification_email(to: str, link: str, name: str | None = None, sex: str | None = None) -> bool:
    """The sign-up's confirmation, a welcome (5.12.2026: "Bok "name",
    dobrodošao!"): its words as the sex chosen at sign-up reads them."""
    return _mail(to, "Dobrodošao/la u QMT — potvrdi email", sex, kicker="Dobrodošlica", heading="Dobrodošao/la u QMT",
                 name=name, preheader="Još samo jedan korak: potvrdi email.",
                 body=_p("Drago nam je što si s nama! Još samo jedan korak: potvrdi da je ovo tvoja email adresa "
                         "i račun je spreman.")
                 + _p("Nakon toga možeš rezervirati termine, voditi svoj karton i pisati treneru."),
                 link=(link, "Potvrdi email"),
                 note="Link vrijedi 24 sata. Ako se nisi ti registrirao/la, slobodno ignoriraj ovu poruku.")


def send_account_exists(to: str, login_link: str, reset_link: str, name: str | None = None,
                        sex: str | None = None) -> bool:
    """A sign-up with an address that has an account already (5.12.2026,
    the security review: the sign-up page said "Račun već postoji", so
    anyone could test whether an address is a member): the page is the one
    every sign-up gets, and the account's owner learns it by email."""
    return _mail(to, "Već imaš QMT račun", sex, kicker="Tvoj račun", heading="Već imaš račun", name=name,
                 preheader="S ovom adresom račun već postoji.",
                 body=_p("Netko je upravo pokušao otvoriti novi QMT račun s ovom email adresom, a račun s njom "
                         "već postoji. Ako si to bio/la ti, samo se prijavi.")
                 + _p(f'Ne sjećaš se lozinke? <a href="{reset_link}" style="color:{RED_TEXT}">Postavi novu</a>.'),
                 link=(login_link, "Prijavi se"),
                 note="Ako nisi ti, ignoriraj poruku — ništa se nije promijenilo.")


def send_new_user_notice(owner_email: str, new_email: str, full_name: str | None) -> bool:
    """Tell the owner a new user just VERIFIED (mojimakrosi's pattern — sign-up
    alone can be a bot row that never opens its inbox)."""
    # Escaped: name and email are attacker-controlled and land in the owner's
    # mail client as HTML.
    who = _html.escape(f"{full_name} <{new_email}>" if full_name else new_email)
    return _mail(owner_email, "Novi korisnik — QMT", kicker="Novi član", heading="Novi korisnik", name=None,
                 body=_p("Novi korisnik je potvrdio račun:") + _p(f"<strong>{who}</strong>"),
                 note="Članarinu mu dodijeli na stranici Članarine.")


def send_account_changed(owner_email: str, who: str, before: str, now: str) -> bool:
    """Tell the owner the account members pay to was changed (30.11.2026):
    whoever gets into a staff account could send their money to himself, and
    nobody would see it on the page. Never the whole IBAN in an email: its
    last four digits."""
    last = lambda iban: f"…{iban[-4:]}" if iban else "nema"                # noqa: E731
    return _mail(owner_email, "Promijenjen je račun za uplate — QMT", kicker="Sigurnost", heading="Promijenjen račun",
                 name=None,
                 body=_p(f"Račun na koji članovi uplaćuju je promijenjen: <strong>{last(before)}</strong> → "
                         f"<strong>{last(now)}</strong>.")
                 + _p(f"Promijenio/la: <strong>{_html.escape(who)}</strong>"),
                 note="Ako ovo nije dogovoreno, provjeri podatke za uplatu odmah i promijeni lozinku tog računa.")


def send_password_reset_email(to: str, link: str, sex: str | None = None, name: str | None = None) -> bool:
    """The reset link. Its "tražio/la" as the account's sex reads it (27.11.2026,
    grammar.gendered: User.sex, None for not said, the text as it was)."""
    return _mail(to, "Nova lozinka za QMT", sex, kicker="Tvoj račun", heading="Nova lozinka", name=name,
                 preheader="Link za novu lozinku vrijedi 1 sat.",
                 body=_p("Zatražena je promjena lozinke za tvoj QMT račun. Novu postavljaš jednim klikom:"),
                 link=(link, "Postavi novu lozinku"),
                 note="Link vrijedi 1 sat i može se iskoristiti jednom. Ako nisi ti tražio/la promjenu, ignoriraj "
                      "poruku — lozinka ostaje ista.")


def send_membership_reminder(to: str, plan_label: str, dospijece, *, plan: str, next_payment,
                             name: str | None = None, sex: str | None = None) -> bool:
    """Dospijeće is close: say until when the membership was valid, the last
    day to pay, and what stops working after it. Since 29.11.2026 what
    stops is the plan's (`plan`, its key): a plan that books termini
    (models.SESSION_KINDS) its bookings, the online plan the online
    trainings, prehrana nothing said. Since 15.12.2026 in the member's
    vocabulary of the three dates (the owner: "the 'kraj clanarine' should
    be the date when the subscription ends, not when the end of grace
    period ends"): "Uplata članarine", the membership "vrijedila je do"
    `next_payment`, Kraj (the reminder goes from the payment day on, Kraj
    or later, so the period is over), "uplatu obavi najkasnije do"
    dospijeće; and an uplata extends it by a month from Kraj, said with its
    date (db.next_cycle: the month that began at Kraj, whatever the payment
    day). Until then "Članarina uskoro ističe", "vrijedi do" dospijeće, and
    the extension "od datuma sljedeće uplate", the payment day (9.12.2026),
    which with a payment day after Kraj named a day the period does not
    start on."""
    from .models import PAY_PLANS, SESSION_KINDS

    # a plan paid to the account leads to its payment window (30.11.2026)
    paid = plan in PAY_PLANS
    where = f"/uplata/{plan}" if paid else "/moja-clanarina"
    when, kraj = dospijece.strftime("%-d.%-m.%Y."), next_payment.strftime("%-d.%-m.%Y.")
    if plan in SESSION_KINDS:
        stops = " — nakon toga rezervacije za taj tip termina više ne prolaze"
    elif plan == "online":
        stops = " — nakon toga pristup online treninzima prestaje"
    else:
        stops = ""
    label = _html.escape(plan_label)
    return _mail(to, f"Uplata članarine — {plan_label}", sex, kicker="Članarina", heading="Uplata članarine",
                 name=name, preheader=f"{label}: uplati najkasnije do {when}",
                 body=_p(f"Tvoja članarina <strong>{label}</strong> vrijedila je do <strong>{kraj}</strong> "
                         f"Uplatu obavi najkasnije do <strong>{when}</strong>{stops}."),
                 link=(config.PUBLIC_BASE_URL + where, "Podaci za uplatu" if paid else "Moja članarina"),
                 note=f"Uplata {'na račun ' if paid else ''}produžuje članarinu za mjesec dana od {kraj}")


def send_slots_reminder(to: str, plan_label: str, n: int, until, name: str | None = None, sex: str | None = None) -> bool:
    """Bought termini end unused soon (30.11.2026: each uplata's last a
    month): how many, of which plan, their last day."""
    from .models import plural

    what = f"{n} {plural(n, 'termin', 'termina', 'termina')}"
    return _mail(to, f"Termini uskoro istječu — {plan_label}", sex, kicker="Termini", heading="Termini uskoro istječu",
                 name=name, preheader=f"{what} do {until:%-d.%-m.}",
                 body=_p(f"Neiskorišteno: <strong>{what}</strong> ({_html.escape(plan_label)}), do "
                         f"<strong>{until:%-d.%-m.%Y.}</strong> Nakon tog dana ih više ne možeš rezervirati."),
                 link=(config.PUBLIC_BASE_URL + "/raspored", "Otvori raspored"),
                 note="Ne stigneš ih iskoristiti? Javi se treneru prije tog dana.")


def changed_words(n: int, removed: bool) -> str:
    """The heading of a removal's (`removed`) or a return's email for `n`
    termini, and its notification's title (reminders.tell_changed): "Termin
    je otkazan", "Termini su otkazani", "Termin se ipak održava", "Termini se
    ipak održavaju"."""
    if removed:
        return "Termin je otkazan" if n == 1 else "Termini su otkazani"
    return "Termin se ipak održava" if n == 1 else "Termini se ipak održavaju"


def send_termini_changed(to: str, termini: list[tuple[str, str]], removed: bool, name: str | None = None,
                         sex: str | None = None) -> bool:
    """Staff removed a termin he holds for its date, or closed its day
    (`removed`), or brought it back (15.12.2026; reminders.tell_changed):
    which ones, (title, "sri 16.12. 18:00") as the day-before reminder lists
    them, and what it means for him: removed, "Termin je otkazan" and that
    he may book another; back, "Termin se ipak održava" and that his booking
    stands (only those who still hold it are told). The titles escaped (the
    trainer's text)."""
    rows = "".join(
        f'<tr><td style="padding:10px 14px;background-color:{INSET};border-radius:12px;font:16px/1.4 {FONT};color:{INK}">'
        f'<strong>{when}</strong>&nbsp;&nbsp;{_html.escape(title)}</td></tr>'
        f'<tr><td style="height:6px;line-height:6px;font-size:0">&nbsp;</td></tr>'
        for title, when in termini)
    many = len(termini) > 1
    heading = changed_words(len(termini), removed)
    if removed:
        lead = "Otkazani su termini koje si rezervirao/la:" if many else "Otkazan je termin koji si rezervirao/la:"
        note = "Drugi termin možeš rezervirati u rasporedu."
    else:
        lead = ("Termini koji su bili otkazani ipak se održavaju, a tvoje rezervacije vrijede:" if many
                else "Termin koji je bio otkazan ipak se održava, a tvoja rezervacija vrijedi:")
        note = f"Ne stigneš? Otkaži u rasporedu najkasnije {config.CANCEL_CUTOFF_HOURS} h prije termina."
    first_title, first_when = termini[0]
    return _mail(to, heading if many else f"{heading} — {first_title}", sex, kicker="Raspored", heading=heading,
                 name=name, preheader=f"{first_when}: {_html.escape(first_title)}",
                 body=_p(lead)
                 + f'<table role="presentation" cellpadding="0" cellspacing="0" style="width:100%;border-collapse:separate;margin:4px 0 0">{rows}</table>',
                 link=(config.PUBLIC_BASE_URL + "/raspored", "Otvori raspored"), note=note)


def send_termin_reminder(to: str, termini: list[tuple[str, str]], name: str | None = None,
                         sex: str | None = None) -> bool:
    """Day-before nudge: (title, "pon 8.9. 18:00") pairs, one mail per client.
    The title escaped (29.11.2026): the trainer's text, "Pilates & <core>",
    lands in the member's mail client as HTML."""
    rows = "".join(
        f'<tr><td style="padding:10px 14px;background-color:{INSET};border-radius:12px;font:16px/1.4 {FONT};color:{INK}">'
        f'<strong>{when}</strong>&nbsp;&nbsp;{_html.escape(title)}</td></tr>'
        f'<tr><td style="height:6px;line-height:6px;font-size:0">&nbsp;</td></tr>'
        for title, when in termini)
    word = "rezerviran termin" if len(termini) == 1 else "rezervirane termine"
    first_when, first_title = termini[0][1], termini[0][0]
    return _mail(to, "Podsjetnik — sutra imaš trening", sex, kicker="Podsjetnik", heading="Sutra imaš trening",
                 name=name, preheader=f"{first_when}: {_html.escape(first_title)}",
                 body=_p(f"Sutra imaš {word}:")
                 + f'<table role="presentation" cellpadding="0" cellspacing="0" style="width:100%;border-collapse:separate;margin:4px 0 0">{rows}</table>',
                 link=(config.PUBLIC_BASE_URL + "/raspored", "Otvori raspored"),
                 note=f"Ne stigneš? Otkaži u rasporedu najkasnije {config.CANCEL_CUTOFF_HOURS} h prije termina.")
