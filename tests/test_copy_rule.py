"""The rule that every text a member or a guest reads is editable in place
(25.11.2026, the owner to Amir: "svugdje ikad uvest pravilo da može
uređivat"; to Fable: "If there is a place where he is not allowed to change
text, lets allow it"), held for the pages to come.

A static scan of every member-facing template (the pages a member or a
guest reaches and the partials they print; the staff-only templates stay
as they are): Jinja's comments, tags and expressions, the <script> and
<style> blocks, the <title> block (the page's title stays code) and main's
class block stripped, then the HTML tags; what is left, and the literal
words of the attributes a reader meets in a confirm or a field (placeholder,
data-confirm, data-confirm-title, data-confirm-cta: a value inside them is
an expression, stripped), is a template's literal text. Every fragment that
holds a letter must be a copy slot (src/qmt/copy.py, printed with c.t,
c.opt or copy_text) or be in ALLOWED, the fragments that stay code, each
group with its reason (docs/copy.md, "Every member-facing text"). An allowed
fragment the template no longer prints goes from the list too: it stays
short and true.

Then /tekstovi's grouping (copy.TEXT_PAGES): every plain slot in exactly one
page's area, in the nav's order; and every slot of this build printed by a
template or by the code (a slot no page prints would only be a row there).
"""

from __future__ import annotations

import os
import re
from html import unescape
from pathlib import Path

# as every module, before qmt is imported (config reads them once): never the
# dev DB, and the suite's owner, whichever module the run imports first
os.environ["DATABASE_URL"] = "postgresql+psycopg:///qmt_test"
os.environ["OWNER_EMAIL"] = "trener@test.local"

from qmt import copy
from qmt.web import app as web

TEMPLATES = Path(__file__).resolve().parents[1] / "src" / "qmt" / "web" / "templates"
APP = Path(web.__file__).read_text()
# (8.12.2026) what writes a member's Google Calendar: the slots its
# calendar and events show (gcal_sync.TEXT_KEYS) are printed there
GCAL_SYNC = (Path(__file__).resolve().parents[1] / "src" / "qmt" / "gcal_sync.py").read_text()

ATTRS = ("placeholder", "data-confirm", "data-confirm-title", "data-confirm-cta")
LETTER = re.compile(r"[^\W\d_]")
JINJA = re.compile(r"\{\{.*?\}\}|\{%.*?%\}", re.S)
FIX = "make it a slot (copy.py) or add it to the allowlist with the reason"


def fragments(source: str) -> set[str]:
    """A template's literal texts that hold a letter (the module's docstring)."""
    src = re.sub(r"\{#.*?#\}", " ", source, flags=re.S)
    src = re.sub(r"\{%-?\s*block (title|main_class)\s*-?%\}.*?\{%-?\s*endblock\s*-?%\}", " ", src, flags=re.S)
    src = re.sub(r"<(script|style)\b.*?</\1\s*>", " ", src, flags=re.S | re.I)
    out = set()
    # an attribute's value may hold an expression with quotes in it: tags and
    # attributes are found on the source with every expression masked
    masked = JINJA.sub(lambda m: "\x00" * len(m.group(0)), src)
    for tag in re.finditer(r"<[a-zA-Z][^>]*>", masked):
        for name in ATTRS:
            for m in re.finditer(rf'\s{name}="([^"]*)"', masked[tag.start():tag.end()]):
                raw = src[tag.start() + m.start(1):tag.start() + m.end(1)]
                for part in JINJA.split(raw):
                    part = " ".join(unescape(part).split())
                    if LETTER.search(part):
                        out.add(f"@{name}: {part}")
    text = re.sub(r"<[^>]*>", "\n", JINJA.sub("\n", src))
    for part in text.split("\n"):
        part = " ".join(unescape(part).split())
        if LETTER.search(part):
            out.add(part)
    return out


# The member-facing templates (the brief of 25.11.2026, its decision 1, and
# the karton of the same day): every page a member or a guest reaches, and
# the partials they print. Since 26.11.2026 (build 3) the gym training's two
# pages, the rest bar the player and it share, and the tag chips its "Dodaj
# vježbu" prints (the day editor's and the library's until then); since
# 27.11.2026 the tab "Dvoranski treninzi" (dvoranski.html, build 2 of the
# dvoranski treninzi); since 28.11.2026 (build 3 of the admin view) a
# member's name in his status's colour (_status.html: the head of his own
# menu in base.html, and while staff act as him his karton's and his tab's
# titles); since 30.11.2026 the login's fields, the payment window and an
# online tier's confirmation (a page of each, their inside, the dialog and
# what they share) and the two legal texts' page; that night Cjenik, and a
# plan's button, which it and the landing share.
MEMBER_TEMPLATES = (
    "base.html", "landing.html", "calendar.html", "karton.html", "treninzi.html", "trening_view.html",
    "trening_day.html", "trening_player.html", "trening_kraj.html", "_pass_leave.html", "moja_clanarina.html",
    "_plan_price.html", "_period.html", "_tiers.html", "prehrana.html", "upitnik.html", "_vodic.html", "vodic.html",
    "profil.html", "login.html", "signup.html", "forgot.html", "reset.html", "verify_sent.html", "error.html",
    "karton_trening.html", "karton_trening_osvrt.html", "_rest_bar.html", "_tagbar.html", "dvoranski.html",
    "_status.html", "_login_fields.html", "_uplata.html", "uplata.html", "_pretplata.html", "pretplata.html",
    "pravno.html", "_window.html", "_pay_script.html", "_pay_style.html", "_window_link.html", "cjenik.html",
    # 3.12.2026: "Spol" asked of all (the profile's, the sign-up's, the step
    # before the questionnaire) and the chat with the trainer (its window,
    # its page, the thread they share with staff's)
    "_sex_field.html", "upitnik_spol.html", "_chat.html", "_chat_panel.html", "poruke.html",
    # 5.12.2026: the profile's "Obavijesti" script, shared with staff's card (no text of its own)
    "_push_script.html",
    # 6.12.2026: a verification link's page, which asks for the password
    "verify.html",
    # 7.12.2026: the install steps, the banner's and the profile's card's one source
    "_install.html",
    # 7.12.2026: logging in with Google, its button (the login's page and
    # window, the sign-up's page) and the sign-up's completion page
    "_google_button.html", "google_dovrsi.html",
    # 15.12.2026: the raspored's month's day under its card, and the rows,
    # the plan's dates and the lines under the termini the week shares
    "_raspored_dan.html",
    # 17.12.2026: a termin's window, which the gym's tablet shows locked to
    # whoever stands at it (its head, the names, the picker, the day's termini)
    "_tablet.html",
)
# The templates only staff reach: they stay as they are (the owner was told so).
# Since 27.11.2026 (build 3 of the dvoranski treninzi) Amir's templates' list
# and editor; from the evening of that day until 28.11.2026 the search for a
# member (_member_find.html), which went; since 28.11.2026 (build 2 of the
# admin view) the admin's lists of members, Kartoni and Dvoranski treninzi
# (/kao's page with their own words); since 30.11.2026 the account and its
# prices.
STAFF_TEMPLATES = (
    "clanarine.html", "korisnici.html", "statistika.html", "roster.html", "template_edit.html",
    "treninzi_admin.html", "trening_edit.html", "trening_day_edit.html", "vjezbe.html", "vjezba.html",
    "tekstovi.html", "kao.html", "kao_zapisi.html", "dvoranski_predlosci.html", "dvoranski_predlozak.html",
    "kartoni.html", "dvoranski_clanovi.html", "uplata_podaci.html",
    "poruke_clanovi.html", "poruke_clan.html",   # the trainer's inbox and a thread (3.12.2026)
    # Poruke's other two pages, messages to many and the hours, and the chips between the three (5.12.2026)
    "poruke_obavijesti.html", "poruke_postavke.html", "_poruke_nav.html",
    "_places.html",                          # a termin's places, in Termini's forms (1.12.2026)
    # (15.12.2026) the raspored's admin view: its bar, a day's tools, "+ Termin",
    # and a termin's inside, its page's and its panel's there
    "_raspored_admin.html", "_roster.html",
    # (17.12.2026) its edit mode, the weekly timetable's grid (Termini, admin.html, went that day)
    "raspored_uredi.html",
    # (17.12.2026) a termin's window unlocked, staff's alone: "← Raspored",
    # the lock's dialog, "Termin", the facts (the lock draws none of it)
    "_tablet_admin.html",
)

# a sentence built around a value: the fixed words whose grammar hangs on a
# count, a date, a name or a number (a slot when they read as a phrase of
# their own: "Preporučeno:", "Članarina vrijedi do", not these)
ALLOWED: dict[str, set[str]] = {
    "base.html": {
        # the nav: the tabs (Dvoranski treninzi since 27.11.2026), and since
        # 28.11.2026 (build 2 of the admin view) the admin view's three
        # menus, their items and the drawer's captions (Članovi, Treninzi,
        # Sadržaj; Admin ▾ and the captions "Kao član" / "Admin" until then),
        # the owner's Statistika, the account menu and its switch between
        # a staff account's two views (staff's own chrome; the bar's room
        # is measured: tests/test_nav.py)
        "Početna", "Raspored", "Karton", "Dvoranski treninzi", "Online treninzi", "Moja članarina", "Cjenik", "Prehrana",
        "Članovi", "Treninzi", "Sadržaj", "Kartoni", "Vodič",
        "Gledaj kao član", "Trenutne članarine", "Upitnik", "Vježbe", "Tekstovi", "Korisnici",
        "Statistika", "Prijava", "Registriraj se", "Kontakt", "Profil", "Tamna tema", "Odjava",
        "Pogled člana", "Admin pogled",
        "Poruke",                            # Članovi ▾'s inbox (3.12.2026), staff's chrome
        # the strip over every page while staff act as a member (26.11.2026):
        # staff's own chrome, which a member never reads
        "Gledaš kao:", "Izađi",
        # the brand, in the bar and on the install banner
        "Quality Movement Training", "QMT",
        # the copy editor's own bar (staff, edit mode)
        "✎ Uredi tekstove", "Enter = novi red · ⌘/Ctrl+Enter = spremi", "Spremi", "Zadano", "Odustani",
        # the osvrt prompt's sentence for 2 or more: its plural follows the count
        "odrađena termina još čekaju tvoj osvrt.", "odrađenih termina još čeka tvoj osvrt.",
    },
    "landing.html": {
        # the editor's own controls (edit mode only)
        "Ukloni sliku", "Obriši najavu", "+ Dodaj najavu", "Obriši karticu", "+ Dodaj karticu",
        # (30.11.2026: what a card's button opens)
        "Gumb otvara", "Kontakt", "Uplatu:",
        # the studio's address and email: each the text of the link it opens (the map, mailto:)
        "Virovska ulica 1, 10040 Zagreb", "qualitymovementtraining@gmail.com",
    },
    "_chat.html": {
        # a thread's words for staff alone, the same macro drawing it for them
        # (the member's are slots: poruke.me, .trainer, .read)
        "pročitano",
    },
    "_chat_panel.html": {
        # (5.12.2026) the line under the member's window while staff act as
        # him, staff's own words, which a member never reads
        "Pregled: poruke piše član sam, ovdje ih samo vidiš.",
    },
    "profil.html": {
        # (5.12.2026) the line under the "Obavijesti" card's preview while
        # staff act as the member: staff's own words, which a member never reads
        "Pregled: obavijesti član uključuje sam, na svom uređaju.",
        # (16.12.2026) the card on a staff account's own profile: its lead and
        # its "not here", Poruke → Postavke's words, which a member never reads
        "Na ovom uređaju, kad član pošalje poruku u radnom vremenu. Svaki uređaj uključuješ posebno.",
        "Ovaj preglednik ne podržava obavijesti.",
    },
    "cjenik.html": {
        # the editor's own controls (edit mode only)
        "Obriši uslugu", "+ Dodaj uslugu",
    },
    "calendar.html": {
        # a confirm that names the termin (its title, day and time)
        "@data-confirm: u", "@data-confirm: Mjesto se oslobađa za druge.", "@data-confirm: . Mjesto se oslobađa za druge.",
        # a value's sentence: the repeat's count, the paket's size, the hours, the places
        "— još", "Paket od", "treninga je popunjen, ostatak nije rezerviran.", "h prije termina", "h prije termina.",
        "mjesta",
        "do",                                # "2 do 5.12., 8 do 30.12.": bought termini and their last day
    },
    # (15.12.2026) the lines the week and the month's day share, calendar.html's until then
    "_raspored_dan.html": {
        "unaprijed.",                        # a value's sentence: the weeks of the booking window
        # a staff account's member view (28.11.2026): its line in the booking
        # gate's place, staff's own chrome, which a member never reads
        "Admin račun ne rezervira termine.",
    },
    "karton.html": {
        # the karton's own build (25.11.2026; docs/karton.md, "Texts"):
        # its value sentences, the confirms that name a value, the fields
        # whose label says a size in MB, the crumb, the editor's panel
        "@data-confirm: Unos", "@data-confirm: kg", "@data-confirm: od", "@data-confirm: i njegov dokument bit će trajno obrisani.",
        "@data-confirm: kg od", "@data-confirm: bit će trajno obrisan.", "@data-confirm: Dokument „",
        "@data-confirm: ” bit će trajno obrisan.", "@data-confirm: Fotografija za", "@data-confirm: bit će trajno obrisana.",
        "kg", "Kartoni", "Karton —", "god.", "Bolovi", "bodova", "Razina",
        # (1.12.2026: the programmes' half only for a member who has them)
        "od 3", "— programi na /treninzi prate ovu razinu", "Dokument (pdf, jpg, png ili webp, do", "MB)", "cm",
        "Fotografija (jpg, png ili webp, do", "Zadnji put:", "Procjena maksimuma:", "napor", "od",
        "Svi tekstovi kartona",
        "Ovdje su i tekstovi koje vidi samo član ili su u prozorima za potvrdu. Promjena u prozorima i poljima vidi "
        "se nakon osvježavanja stranice.",
        # the trainer's view's way into the member's account (26.11.2026):
        # staff's own chrome, as the strip over a page while acting, and the
        # caption over what only the trainer reads of the upitnik while
        # staff act as a member (the Karton tab's search, its label, its
        # select's first option and its no-JS button, is _member_find.html's
        # since the evening of 27.11.2026: staff's alone)
        "Otvori kao član", "Vidi samo trener",
        # since 7.12.2026 a termin ahead's diary row for staff acting as the
        # member, its way into a training not his yet, "Pripremi trening"
        # (its line of when it opens for him is code; the words of the tab's
        # card from the evening of 27.11.2026 until then): staff's own
        # chrome, which a member never reads
        "Pripremi trening",
    },
    "treninzi.html": {
        # staff's /treninzi (28.11.2026, build 2 of the admin view): the
        # member's list of every online programme by razina, its lead and
        # its link to the admin's table, and a razina with none: staff's
        # own chrome, which a member never reads
        "Svi online programi, po razini. Uređuješ ih u adminu:", "Treninzi → Online treninzi",
        "Nema programa za ovu razinu.",
    },
    "trening_view.html": {
        "Treninzi",                          # the crumb
        "· odrađen",                         # "odrađen 2×": a count
    },
    "trening_day.html": {
        "Treninzi", "Trening",               # the crumbs ("Trening 2")
        "Vježba",                            # "Vježba 3": a count's label, as "Trening 2"
        "· napor",                           # the history's line: "napor 7", a value
    },
    "trening_player.html": {
        "Krug", "od",                        # "Krug 2 od 3", "Krug 2": the round's number
        "Vježba",                            # "Vježba 3"
        "Odrađena serija",                   # a screen reader's words, as an aria-label
    },
    "karton_trening.html": {
        "Krug",                              # "Krug 2", a Kružni set's Krug's number, as the player's round's
        # "promijeni datum"'s time of day for staff acting as the member
        # (28.11.2026): staff's own chrome, which a member never reads
        "Vrijeme (neobavezno)",
    },
    "dvoranski.html": {
        # (a later termin's "Pripremi trening", staff's here from the evening
        # of 27.11.2026, is the karton diary's since 7.12.2026: karton.html)
        # since 28.11.2026, for staff acting as the member alone: the form's
        # time of day and the gym plan the training counts against (each
        # plan's words code), and the sentence under the gate of a member
        # with no gym plan
        "Vrijeme (neobavezno)", "Članarina",
        "Član nema aktivnu članarinu za dvoranu, pa mu se trening ne može dodati.",
    },
    "_tagbar.html": {"još"},                 # "još 5": a count (the tag chips past the first twelve)
    # a member's status after his name (28.11.2026, build 3 of the admin
    # view): a screen reader's words alone, never shown (.st-sr), as
    # trening_player's "Odrađena serija"; the code's own words, as the
    # status is the code's (models.member_status). What a member reads of
    # his plans' states are /moja-clanarina's chips, slots (clanarina.chip.*)
    "_status.html": {", članarina aktivna", ", plaćanje dospijeva", ", članarina istekla", ", bez članarine"},
    "trening_kraj.html": {
        "od",                                # "6 od 8 vježbi"
        "Započet", "i nije završen — nastavak više nije moguć.",   # around its day ("jučer")
    },
    "moja_clanarina.html": {
        # the tier switch's confirm around a count and an amount
        "@data-confirm: Novi paket vrijedi odmah —",
        "@data-confirm: mjesečno. Razliku za ostatak ovog ciklusa Stripe obračuna na sljedećem računu.",
        "@data-confirm-title: Promijeniti na", "@data-confirm-title: treninga?",
        "treninga mjesečno", "od", "u ovom ciklusu", "treninga ·",   # counts
        "Ovo vidi član bez članarine:",      # the editor's caption over his preview
    },
    "_tiers.html": {"treninga ·"},           # "16 treninga · 80 €": a count and an amount
    "upitnik.html": {
        # the editor's own controls of a question (edit mode only)
        "Obriši pitanje", "Dio", "Vrsta", "Bodovanje", "Uloga", "Pita se", "Uvijek", "Samo ako …", "Pitanje",
        "Odgovor", "ili više", "Nijedno pitanje se ne boduje — svi dobivaju početnu razinu.",
        "Ovo vidi član koji odgovori", "ili više:", "+ Dodaj pitanje",
        "Kome",                              # whom a question is asked (3.12.2026)
    },
    "verify_sent.html": {
        "Link (dev)", "Email nije konfiguriran (dev) — evo linka:",   # the dev server's, never on prod
        "Ako račun za", "postoji, poslali smo link za novu lozinku.",   # around the address typed
    },
    # (17.12.2026) the gym tablet's lock: its way to the day's termini and its
    # door, the PIN's dialog with its two refusals and "Odjava" beside it:
    # staff's own chrome, fixed text (the brief's decision 14), which a member
    # standing at the tablet sees but never uses. What he reads is a slot (tablet.*)
    "_tablet.html": {
        "Termini danas", "Otključaj", "Otključaj tablet", "PIN računa koji je zaključao tablet.", "PIN",
        "Pogrešan PIN.", "Previše pogrešnih PIN-ova — pokušaj ponovno za minutu.", "Odjava",
    },
}


def test_every_member_facing_template_is_scanned_and_the_staff_ones_are_not():
    """The scan's list is every template there is, but the staff-only ones."""
    every = {p.name for p in TEMPLATES.glob("*.html")}
    assert set(MEMBER_TEMPLATES) | set(STAFF_TEMPLATES) | {"_copy.html"} == every
    assert not set(MEMBER_TEMPLATES) & set(STAFF_TEMPLATES)
    assert set(ALLOWED) <= set(MEMBER_TEMPLATES)


def test_a_member_facing_template_prints_no_literal_text_but_the_allowed():
    """Every literal text of a member-facing template is a slot or allowed
    with its reason; an allowed one the template no longer prints is taken
    off the list."""
    problems = []
    for name in MEMBER_TEMPLATES:
        found, allowed = fragments((TEMPLATES / name).read_text()), ALLOWED.get(name, set())
        problems += [f"{name}: {f!r} — {FIX}" for f in sorted(found - allowed)]
        problems += [f"{name}: {f!r} is allowed but no longer printed: take it off the list" for f in sorted(allowed - found)]
    assert not problems, "\n".join(problems)
    # short (118 on 25.11.2026, most of them the nav, the karton's and the
    # upitnik editor's; 125 since 26.11.2026: the gym training's crumbs and
    # the tag chips' count; 128 since build 4 the same day: the Karton tab's
    # way into a member's app, its label and its select's first option, and
    # the caption "Vidi samo trener" while staff act as a member; 129 since
    # build 3's part B, the gym training's round "Krug 2"; on 27.11.2026
    # the crumb of a member's karton, the owner's view, "Korisnici" where
    # it said "Trenutne članarine"; 130 since the same day: that crumb
    # "Karton" (the view staff's again, the Karton tab's search opening
    # it) and the search's no-JS button "Otvori karton"; 128 since build 1 of
    # the dvoranski treninzi, 27.11.2026: the gym training's page took the
    # player's layout, its crumbs gone, "← Natrag" the player's slot; 129
    # since build 2 the same day: the nav's tab "Dvoranski treninzi"; 130
    # since build 3: staff's "Predlošci treninga →" on their own tab; 128
    # since the evening: the Karton tab's search's three went with it to
    # _member_find.html, staff's, and staff's "Pripremi trening" came; 132
    # since 28.11.2026: staff plan a member's training outside a termin, the
    # tab's "Vrijeme (neobavezno)" and "Članarina", the training page's
    # "Vrijeme (neobavezno)", and the sentence under a member's gate for
    # staff, each read only while staff act as the member; 140 since
    # 28.11.2026, build 2 of the admin view: the bar's three menus, Kartoni
    # and Vodič among their items, the view switch's two words, less Admin
    # ▾'s "Admin" and the caption "Kao član"; the read-only karton's crumb
    # "Kartoni" where it said "Karton"; staff's member view's line on the
    # raspored, staff's /treninzi's lead, its link and a razina with none;
    # "Predlošci treninga →" gone from the tab; 144 since build 3 of the
    # admin view, the same day: a member's status's four words for a screen
    # reader, _status.html's; 147 since 30.11.2026: the editor's "Gumb
    # otvara" on a gym card and two of its choices; 148 the same evening, the
    # "do" between bought termini and their last day; 149 that night, the
    # nav's Cjenik; 152 since 1.12.2026: the editor's two controls on
    # Cjenik's own lines, and the karton's razina sentence in two halves, the
    # second for a member with programmes; 155 since 3.12.2026: Članovi ▾'s
    # Poruke, the questionnaire editor's "Kome" and a thread's "pročitano"
    # for staff; 156 since 5.12.2026: the line under the chat's window
    # while staff act as the member; 157 the same day, the line under the
    # profile's "Obavijesti" while they do; 164 the same evening, the month
    # view's day lines' seven counted words; 172 since 17.12.2026, the gym
    # tablet's lock: "Termini danas", its door "Otključaj" and the PIN's
    # dialog, staff's chrome a member sees on the shared tablet): a long
    # list means texts were left out
    assert sum(len(v) for v in ALLOWED.values()) <= 172


def test_the_scan_sees_a_new_literal_and_strips_what_is_code():
    """The scan itself: a literal word in a tag's text, a placeholder and a
    confirm's words are found; a slot's call, a comment, a script, a style,
    the title and an expression inside an attribute are not."""
    source = ('{% block title %}Naslov — QMT{% endblock %}{# Komentar #}<style>.a { content: "Stil"; }</style>'
              '<script>var x = "Skripta";</script><p class="hint">{{ c.t("raspored.head.title") }} Novi tekst</p>'
              '<input placeholder="npr. nešto"><form data-confirm-title="{{ copy_text(\'x\', t) }}" '
              'data-confirm="{{ s.title }} bit će obrisan." data-confirm-cta="{{ "Makni" if a else "Otkaži" }}">'
              '<button>{{ "Kreni" if a else "Stani" }}</button>')
    assert fragments(source) == {"Novi tekst", "@placeholder: npr. nešto", "@data-confirm: bit će obrisan."}


def test_every_plain_slot_is_on_the_texts_page_once():
    """/tekstovi's grouping (copy.TEXT_PAGES): every plain Slot in exactly
    one page's area, none twice, no list, table, switch or photo among them;
    the pages in the nav's order, an address where staff open the page, the
    lists' line where the page has lists, tables or cards of its own; each
    area's keys in the registry's order."""
    plain = [k for k, s in copy.SLOTS.items() if type(s) is copy.Slot]
    placed = [k for *_, areas in copy.TEXT_PAGES for _, keys in areas for k in keys]
    assert sorted(placed) == sorted(plain) and len(placed) == len(set(placed))
    assert [page for page, *_ in copy.TEXT_PAGES] == [
        "Početna", "Raspored", "Karton", "Online treninzi", "Trening (izvođenje)", "Trening u dvorani",
        "Moja članarina", "Cjenik", "Uplata na račun", "Pretplata (online)", "Uvjeti i ugovor", "Zaštita podataka",
        "Prehrana", "Upitnik",
        "Poruke treneru", "Vodič", "Profil", "Prijava i registracija", "Aplikacija"]
    # "Trening u dvorani" opens at its tab since 27.11.2026 (build 2 of the
    # dvoranski treninzi: /dvoranski, which staff open for their own trainings)
    assert {page: href for page, href, *_ in copy.TEXT_PAGES} == {
        "Početna": "/", "Raspored": "/raspored", "Karton": "/karton", "Online treninzi": "/treninzi",
        "Trening (izvođenje)": None, "Trening u dvorani": "/dvoranski", "Moja članarina": "/moja-clanarina",
        "Cjenik": "/cjenik", "Uplata na račun": "/uplata/reformer", "Pretplata (online)": "/pretplata/start",
        "Uvjeti i ugovor": "/uvjeti-koristenja", "Zaštita podataka": "/privatnost",
        "Prehrana": "/prehrana", "Upitnik": "/upitnik", "Poruke treneru": "/poruke", "Vodič": "/vodic", "Profil": "/profil",
        "Prijava i registracija": None, "Aplikacija": None}
    assert [page for page, _, lists, _ in copy.TEXT_PAGES if lists] == ["Početna", "Cjenik", "Upitnik", "Vodič"]
    order = {k: n for n, k in enumerate(copy.SLOTS)}
    for page, _, _, areas in copy.TEXT_PAGES:
        assert areas and all(keys for _, keys in areas), page
        for area, keys in areas:
            assert list(keys) == sorted(keys, key=order.get), (page, area)
    karton = next(areas for page, *_, areas in copy.TEXT_PAGES if page == "Karton")
    assert karton == copy.KARTON_PANEL                       # the karton's areas are its panel's


# the slots of this build (25.11.2026): the pages that had none, and what
# was still a literal on the landing, /moja-clanarina and /prehrana
BUILD_PREFIXES = ("raspored.", "treninzi.", "program.", "dan.", "player.", "kraj.", "leave.", "profil.", "auth.",
                  "app.", "period.", "landing.")
BUILD_KEYS = {
    "clanarina.h.title", "clanarina.plan.kicker", "clanarina.fact.price", "clanarina.fact.paid",
    "clanarina.fact.next", "clanarina.fact.until", "clanarina.fact.paket", "clanarina.fact.used",
    "clanarina.fact.extended", "clanarina.fact.slots", "clanarina.fact.slots_until",
    "clanarina.portal", "clanarina.switch.kicker", "clanarina.switch.cta", "clanarina.to_card.hint",
    "clanarina.to_card.go", "clanarina.subscribe", "clanarina.lapsed.hint",
    "clanarina.addon.gym", "clanarina.addon.online", "clanarina.bills.portal", "clanarina.bills.col_date",
    "clanarina.bills.col_plan", "clanarina.bills.col_amount",
    "prehrana.kicker", "prehrana.text_a", "prehrana.text_app", "prehrana.text_b", "prehrana.hint_a",
    "prehrana.hint_bold", "prehrana.hint_b", "prehrana.open"}
BUILD = [k for k in copy.SLOTS if k.startswith(BUILD_PREFIXES) or k in BUILD_KEYS
         or k.startswith(("clanarina.chip.", "clanarina.status."))]


def test_every_slot_of_this_build_is_printed_by_a_template_or_the_code():
    """Each one's key is written in a template or in app.py (PLAN_LINKS' doors),
    or since 8.12.2026 in gcal_sync.py (what his Google Calendar shows of a
    termin, TEXT_KEYS: the calendar link's feed printed them in app.py
    until it went), but the two families a template names by a value: the reasons a date
    was not booked (raspored.report.why_<key>: the redirect's reason keys,
    app.SKIP_KEYS) and a plan's chip (clanarina.chip.<kind>: the kinds
    app.py gives it). Every one a plain Slot of every text's cap, its label
    unique in the editor's bar. 270 since 26.11.2026: the profile's
    "Visina (cm)" left (the karton's since), the phone reminder's three
    came (app.phone.*); 271 the same day, a dvoranski day's empty slot on
    the day's page (dan.slot, "Prazno mjesto"); 274 since 27.11.2026, the
    profile's "Spol": its label, its none option and its hint
    (profil.form.sex*); 270 since 30.11.2026: that hint left, and the
    raspored's two views' words and its month's two arrows' (icons since),
    and a plan's "Produljeno za" came (clanarina.fact.extended); 271 the
    same evening, the month's legend for the grace week; then 279, the
    plans held by termini; then 282, the login window's line, what it goes
    on to and whom to ask (auth.modal.*); then 294, the profile's
    "Obavijesti" (profil.push.*); then 297, until when bought termini last
    and that they have ended; then 294, the desktop's three week buttons
    gone (arrows and icons at every width); 297 since 1.12.2026: the card
    that asks for the questionnaire came (raspored.upitnik.*, four) and
    Cjenik's "Najpopularnije" went; 298 since 3.12.2026, "Odaberi…" in
    "Spol" until one is chosen (profil.form.sex_choose); 303 since
    5.12.2026, the notifications reminder (app.push.*); 304 the same
    evening, the month's legend for its bars (raspored.month.legend_busy);
    308 since 6.12.2026, the sign-up's line on the legal pages
    (auth.signup.legal_*, four); 313 the same day, the verification link's
    page, which asks for the password (auth.confirm.*, five); 333 since
    7.12.2026, a member's termini in his own calendar: the profile's card
    and what his calendar shows of a termin (profil.kalendar.*, nineteen)
    and the next termin's way to the card (raspored.next.calendar); 338
    the same day, logging in with Google (auth.google.*, four: the word
    over its button, the button, the failure, the completion page's line)
    and the profile's line for an account with no password
    (profil.account.google); 351 since 8.12.2026, his Google calendar's
    block on the card, the caption over the link under it and the link's
    own lead and hint there (profil.kalendar.g_*, .other, .other_lead,
    .other_hint, thirteen); 334 the same day, the link gone: its card's
    texts (profil.kalendar.*, eighteen), the Google block's own title and
    the next termin's way to the card (raspored.next.calendar) went, the
    raspored's Google calendar card came (raspored.gkal.*, three); 338
    since 15.12.2026, a plan's two dates under the month and the week
    (raspored.plan.was and .pay), the month's line with no day open
    (raspored.month.pick) and /moja-clanarina's paid period over before a
    later payment day (clanarina.status.was)."""
    assert len(BUILD) == 338
    sources = APP + GCAL_SYNC + "".join((TEMPLATES / n).read_text() for n in MEMBER_TEMPLATES)
    why = {k for k in BUILD if k.startswith("raspored.report.why_")}
    chips = {k for k in BUILD if k.startswith("clanarina.chip.")}
    assert why == {f"raspored.report.why_{key}" for key in web.SKIP_KEYS.values()}
    assert "raspored.report.why_" in sources
    assert {k.rsplit(".", 1)[1] for k in chips} == {"active", "due", "lapsed", "spent", "cancelling"}
    assert all(re.search(rf'chip = \("{k.rsplit(".", 1)[1]}", ', APP) for k in chips)
    unused = [k for k in BUILD if k not in why | chips and f'"{k}"' not in sources and f"'{k}'" not in sources]
    assert not unused, f"slots no page prints: {unused}"
    for key in BUILD:
        slot = copy.SLOTS[key]
        assert type(slot) is copy.Slot and slot.max == copy.CAP and slot.label, key
        assert slot.default and copy.clean(slot.default) == slot.default, key
    labels = [copy.SLOTS[k].label for k in copy.SLOTS if type(copy.SLOTS[k]) is copy.Slot]
    assert len(labels) == len(set(labels))                   # the bar names each text apart
