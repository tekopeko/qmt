"""Texts the trainer or owner may edit in place.

Each slot is a piece of copy on a public page. Until 16.10.2026 every slot had
a character limit its box could take, proven in a browser at four widths. The
owner lifted those limits that day: the copy comes first, and a design pass
fits the boxes to it once the texts are final. What is left is a cap, CAP
characters (2000) per text or list item and CAP_ITEMS (12) items per list: a
guard against a stray paste, not a design limit. Line breaks are kept
(clean() below) and show: _copy.html prints every text in a .t span, which
base.html sets in white-space: pre-line. tests/test_copy.py now guards
overflow only: long texts and line breaks may make a box tall, never widen or
clip a page. Defaults are the texts the templates shipped with: nothing
changes until someone edits.

Adding a slot is one line here plus `{{ c.t("the.key") }}` in the template
(see _copy.html). The tests pick it up by themselves: every slot must appear
on a page, and no page may overflow with it.

An emptied text stays empty since 20.10.2026 (the owner: "once he removes
the text, the text box and the space it occupies gets removed"): POST
/copy/{key} stores it as "", a visitor gets nothing for it (_copy.html), and
the editor keeps an empty box to click in edit mode. Zadano (reset=1) is
how a default comes back. The numbers are the exception, a Slot with
required=True (every price.<plan>.amount and .year_amount, addon.online,
addon.dvorana: "the number is the only thing that is not free text"):
emptied, its default comes back, as every text's did until that day. A
list's emptied item goes and a row's emptied cell stays empty, as before.

A ListSlot is a list of short texts the editor can add to and remove from, not
only retype — the bullets on the landing's offer cards. It is stored as ONE
site_copy row whose text is a JSON array of cleaned, non-empty strings; no row
means the default list. Its caps are a count (max_items) and a length per item
(max_chars). Printed with `{{ c.points("the.key") }}`.

The extra lines are ListSlots too, whose default is empty (20.10.2026, the
owner: "Can we also create a functionality to add text cells?"): plain
lines of text, no bullet, that the editor adds with "+ Dodaj tekst" and
removes with a ✕, under every card's bullets on the landing, in its contact
block and under its headline (the *.extra slots below; a gym card's are its
row's, GYM_CARD_SLOTS["extra"]). Printed with `{{ c.lines("the.key") }}`,
the same list as c.points prints. Until a line exists a visitor gets
nothing for one, so the page is as it was ("It doesnt change anything with
the current design right? Only if someone actually adds the text").

A RowsSlot is a table of rows of two texts the editor can add to and remove
from, not only retype — the landing's opening hours (20.10.2026, the owner's
friend: he emptied "uto" and the box stayed; "make it rows which can be
removed"). It is stored as ONE site_copy row whose text is a JSON array of
two-item arrays; no row means the default rows. A cell may be empty: that
is the point, "uto" with nothing beside it stays so, and an emptied cell is
the one text that does not get a default back (a row has none per cell). A
row whose two cells are both empty goes. Its caps are a count (max_rows)
and a length per cell (max_chars). Printed with `{{ c.rows("the.key") }}`.

A FlagSlot is a switch, not a text: whether a part of a page shows at all.
It is stored like any slot, as the text "on" or "off"; no row means the
default. Read with `copy_flag("the.key", copy_texts)` (flag_on below). In
edit mode the editor flips it with a toggle (.ed-flag, base.html); a visitor
never gets the markup of what a flag hides.

An ImageSlot is a photo, not a text, the way Shape's photo cards carry
theirs. It is stored like any slot, its text the stored file's name; no row
means no photo. Only POST /copy/{key}/slika writes it: the upload is turned
upright, shrunk to a 1600px JPEG and kept where programme media is kept
(storage.py: R2 on prod), and reset=1 on POST /copy/{key} removes file and
row. Read with `copy_image("the.key", copy_texts)` (image_name below). The
photo is public, as the landing is: GET /slika/{name} serves the names an
ImageSlot or an announcement holds and nothing else. In edit mode the editor
picks a file with "Dodaj sliku" / "Promijeni sliku" and removes it with
"Ukloni sliku" (.ed-img, base.html).

The landing's announcements (#aktualno, in the hero) are what both types are
for, and since 18.10.2026 they are rows, not slots: the gym owner adds,
hides and deletes them himself, up to eight (models.Announcement, db.py;
until then two fixed sets of slots, event1.* / event2.*). The editor edits
them as it edits slots, through virtual keys, aktualno.<id>.<field>, on the
same routes (POST /copy/{key} and /copy/{key}/slika, app.py):
ANNOUNCEMENT_SLOTS below says how each field is edited (a text is a Slot
whose default is a new card's placeholder, the switch a FlagSlot, the photo
an ImageSlot) and ANNOUNCEMENT_COLUMNS where a row keeps a text. No entry of
SLOTS is a flag or a photo since then (but for the tiers' three add-on
switches, from 20.10.2026 until their line went on 21.10.2026); the types
stay for the announcements, and for any slot that is one.

The gym's cards (#dvorana, under the online tiers) went the same way on
20.10.2026: Dvorana and Individualno were two fixed sets of slots
(offer.dvorana.* / offer.individualno.*), and the gym owner adds his own
offers beside them now, hides and deletes them, up to eight
(models.GymCard, db.py). The editor names their fields with virtual keys,
dvorana.<id>.<field>, on POST /copy/{key}: GYM_CARD_SLOTS below says how
each is edited (a text a Slot, the bullets and the extra lines a ListSlot
each, the switch a FlagSlot; no photo) and GYM_CARD_COLUMNS where a row
keeps a text.

The upitnik's questions (/upitnik) went the same way on 26.10.2026: the
gym owner's fifteen were fixed in code, only their words slots
(upitnik.q<n>.*), and he adds, removes, hides, reorders and classifies
them now (models.UpitnikQuestion, db.py; the owner: "so that Amir can
also add or remove questions from the questionnaire"). The editor names
their texts with virtual keys, upitnik.<id>.<field>, on POST /copy/{key}:
UPITNIK_QUESTION_SLOTS below (a text a Slot, the options a ListSlot) and
UPITNIK_QUESTION_COLUMNS. What a question is and does (its part, kind,
scoring, role, switch, and since 27.10.2026 the earlier question and the
answer it is asked after) is no text: POST /upitnik/pitanje/{id}. The words
around the questions stay slots (upitnik.*: the title, the parts'
headings, yes / no, the consent, the buttons, the pain sentence).

The guide through the training (29.10.2026, the owner: "a guide through
the training" that a client reads before the questionnaire, "editable text
which Amir can change as he likes") is slots too, vodic.*: the gym owner's
text in eleven sections (VODIC_SECTIONS below), each the same four slots,
a heading, its lines, a list and the lines under the list, any of them
empty if he likes; then the guide's title and its button. _vodic.html
prints it, on /upitnik's first screen and on /vodic.

The karton's texts (25.11.2026, the owner: "In the moji karton tab, lets
allow the admin to change all of the text, like in other tabs as well")
are slots too, karton.<area>.<name>: every static text karton.html
prints, its headings, leads, hints, empty lines, kickers, chips, form
labels, buttons, links, <summary> texts, table headers, the exercise
block's words and the confirm dialogs' texts, the member's own karton, a
staff member's own and the trainer's view of a client each with its own
variant where they differ (karton.staff.*). Their defaults are the texts
as the page printed them, so nothing changes until someone edits; a
control's words are required (its default comes back when emptied), a
lead, a hint, a kicker, a chip or an empty line is not (emptied, a reader
gets nothing for it). A text in an attribute (a confirm's, a placeholder)
prints with copy_text, and the editor reaches it, and every text only a
member or the trainer's view shows, in the panel "Svi tekstovi kartona"
at the bottom of his own karton in edit mode (KARTON_AREAS, KARTON_PANEL).
What stays code there: a sentence built around a value (the head line,
"Razina 2 od 3 — …", "napor 7/10", "3 vježbe", "6 od 8 vježbi · 38 min",
"Karton — <ime>", a confirm that names a value, the photo field's label
and since 25.11.2026 the document fields' with their size in MB, the
exercise history's "Zadnji put: …" and "Procjena maksimuma: …", the line
the script writes for an exercise gone from the library), the tables'
cells, LEVELS, FEELING_LABELS and the months
(the app's words everywhere), the upitnik's own questions and answers
(rows and slots of their own), the routes' flashes, every aria-label and
alt, the page's <title>, the crumbs and the nav. Since 26.11.2026 (build 3:
the gym training) the exercise block's words and the osvrt form's left the
registry with the plain form they printed in (karton.log.*, five of
karton.osvrt.*, karton.diary.fill, karton.outside.save,
karton.staff.no_osvrt), and a termin's row and the upcoming termini say the
training's state and its way in (karton.diary.gym_*, karton.termini.gym_*).
Since 27.11.2026 (build 2 of the dvoranski treninzi: the tab) the karton
keeps the record and the tab the forms: "+ Dodaj trening izvan termina" (as it was called) and
its form's words (karton.outside.add, .title, .create, .cancel) and the
upcoming termini's hint (karton.termini.gym_before, .gym_after) left the
registry; their "Upiši trening →" is the raspored's card's alone.

The gym training's page (karton_trening.html and its osvrt's,
karton_trening_osvrt.html; 26.11.2026, build 3) prints slots of its own,
gym.<area>.<name> (the landing's gym.kicker and gym.h2 are the landing's),
and the player's where the same words do the same job (the set table's
headers, the rating, the rest bar, "Kako se izvodi", "Završi trening", the
finish screen's osvrt fields); and since 27.11.2026 the tab "Dvoranski
treninzi" (dvoranski.html, /dvoranski) its own, gym.tab.*, beside the page's
where they say the same (its state line, a training outside a termin's
name, the date field).

Every other member-facing text since 25.11.2026 (the owner to Amir:
"svugdje ikad uvest pravilo da može uređivat"; to Fable: "If there is a
place where he is not allowed to change text, lets allow it"): every
static text of every page a member or a guest reaches is a slot,
<page>.<area>.<name>, its default the text the page printed, so nothing
changes until someone edits. The raspored (raspored.*: the week, the
phone's day and sheet, the month, "Tvoj sljedeći termin", the dialogs, the
gate, the trainer's variants), the online list, a programme and a day
(treninzi.*, program.*, dan.*), the player, its finish screen and its
leave dialog (player.*, kraj.*, leave.*), the profile (profil.*), the
login pages and the login window (auth.*: where the page and the window
say the same words, one slot prints in both), base.html's own pieces, the
error page and the Mjesečno / Godišnje switch (app.*, period.*), and what
was still a literal on the landing (landing.*), /moja-clanarina
(clanarina.*) and /prehrana (prehrana.*). Required as the karton's: a
control's words and a caption before a value ("Odmor između serija:");
not a lead, a hint, a kicker, a chip, a state's word, an empty line or a
placeholder, whose element a reader then does not get (_copy.html's opt,
the pages' copy_on). A text in an attribute or a script prints with
copy_text. Where the same words do the same job in two places (a page and
its window, the online pages' exercise words), one slot prints in both.
TEXT_PAGES below groups every plain slot by page and area for /tekstovi
(Admin ▾ → Tekstovi), where the editor reaches the texts only a member or
a guest ever sees. What stays code: a sentence built around a value (a
count, a date, a name, a number, a plural that follows a count: "odrađen
2×", "6 od 8 vježbi", "Krug 2", "za 3 dana"; its fixed words are a slot
only when they read as a phrase of their own: "Preporučeno:", "Članarina
vrijedi do"), the tables' cells and whatever a row or a model prints
(PLAN_LABELS, SECTIONS, LEVELS, GOALS, FEELING_LABELS, the weekdays, the
months, "danas" / "sutra" / "jučer"), the routes' flashes and refusals,
the emails, every aria-label, alt, title attribute and <title>, the
crumbs, the nav (its room is measured), the editor's own controls, the
strip over every page while staff act as a member (26.11.2026, "Gledaš
kao: …", "Izađi": staff's own chrome), the studio's address, phone and
email (each the text of the link it opens) and the dev server's own lines.
Since 26.11.2026 also the phone reminder's three texts (app.phone.*, the
install banner's card for a member with no phone number).
tests/test_copy_rule.py holds the rule for the pages to come: a literal
text on such a page fails it.

The slash forms (27.11.2026): a text that does not know its reader says
both forms, "bio/la", "sam/a", "siguran/na", and the gym owner may type
his so. A member who gave his sex on the profile (models.User.sex) reads
each in his form, wherever a text prints: _copy.html's macros and
copy_text pass every text through grammar.gendered (the template filter
`gendered`, app.py), by the page's reader (`rod`); one who has not said,
and every guest, reads it as stored. What is stored, and what the editor
edits, is always the text with its slashes: a span resolved for an editor
carries the stored text (data-raw), which edit mode shows and edits.

The price slots (18.10.2026) are plain Slots with one job: every price the
site shows, whether or not Stripe is configured (the landing's and
/moja-clanarina's templates print them, c.t). No Stripe Price overrides them (the owner's call, the
same day: his friend's numbers are the truth); Stripe's Prices are to be
aligned to them in one place when card payments return, and until then only
the tier picker inside the checkout forms (_tiers.html) and a subscriber's
tier switch show a Stripe amount, the one the card is charged. Per plan an
amount and a unit (price.<plan>.amount / .unit), and for the gym's five
plans a yearly amount and unit too (price.<plan>.year_amount / .year_unit,
21.10.2026: the yearly price of the plan's card on /moja-clanarina and of
the landing's gym card the plan prices). No note under a price since that
day: a /moja-clanarina card is one text (cjenik.<plan>.text, below). And
the MojiMakrosi add-on's amount beside online and beside the dvorana
(addon.online / addon.dvorana: the prehrana plan's hint is the one place
they print since 21.10.2026), so the gym owner retypes a price the way he
retypes any text. The amount is text, printed as typed with " €" after it
when it holds a number ("60–80", "30"; not "na upit"). Their defaults
are REFERENCE_PRICES, YEARLY_PRICE and MOJIMAKROSI_ADDON below, the shop's
numbers. Most of them print on two pages, the landing and /moja-clanarina,
the only slots that do: one number, one slot, so an edit shows wherever
that number does.

Every price has its bazna cijena since 23.11.2026 (Croatia's Pravilnik o
isticanju bazne cijene proizvoda, NN 132/2026, in force since 17.11.2026:
beside each retail price the base price, for a service the one applied on
10.9.2026): a slot of its own beside each price slot (BASE_OF: price key ->
base key, price.<plan>.base / .year_base, offer.online*.base / .year_base,
addon.*.base), a number, so required, and the words before it,
price.base_label ("Bazna cijena na 10.9.2026.", the owner's words of 24.11.2026:
the law's day named; for QMove's programmes, first offered on 1.12.2026,
price.base_label_online: base_label below). It prints under its price, "Bazna
cijena: 50 €", wherever the price holds a number and, for a visitor, the
base does too. The first number typed into a price whose base holds none
becomes its base as well (app.py, copy_save); Zadano never touches a base.
A gym card's own prices have theirs in its row (GYM_CARD_BASE_OF). A base
never says "od" (1.12.2026, the owner: "I never want to have things like
"od 30€""): whatever is saved as one loses it (as_base). Nor does a price the
app starts with, or one of production's since that day ("please remove it
from the app completely"); a price is still kept as it is typed.

A text says how many a group takes as {grupa} (GROUP_TOKEN, 1.12.2026),
which every page prints as the studio's one number; the editor sees and
types the word, as the slash forms show him theirs.
"""
import json
import re
from dataclasses import dataclass

from .models import ONLINE_TIER_SLOTS, ONLINE_TIERS, PAY_PLANS, PLAN_LABELS

CAP = 2000       # characters per text or list item, counted after clean()
CAP_LEGAL = 40_000   # the legal texts (30.11.2026, pravno.*.text): pages long


# ---- the three legal texts' defaults (6.12.2026, the owner: "I sent you the
# documents from Amir which he used earlier, can you create something yourself
# in that style and change what is needed and put it there on the page?"):
# Amir's Opći uvjeti and Pravila korištenja teretane, and his privacy form,
# as the app works (data/amir/Nacrt-za-pravnika.docx lists where the papers
# and the app differ); a lawyer still to read them. Edited in place as every
# text; a saved one is the site's, these the defaults ----
PRAVNO_UVJETI = (
    'OPĆI UVJETI POSLOVANJA I PRAVILA KORIŠTENJA DVORANE\n'
    'QUALITY MOVEMENT TRAINING d.o.o.\n'
    '\n'
    'Primjenjuju se od 6. prosinca 2026.\n'
    '\n'
    'I. OPĆE ODREDBE\n'
    '\n'
    'Članak 1.\n'
    'Ovim Općim uvjetima poslovanja (u daljnjem tekstu: „Opći uvjeti“) društvo QUALITY MOVEMENT TRAINING d.o.o., s poslovnim prostorom na adresi Virovska ulica 1, 10040 Zagreb (u daljnjem tekstu: „Pružatelj usluga“), uređuje međusobna prava i obveze s korisnicima svojih usluga (u daljnjem tekstu: „Korisnik“), uvjete pod kojima pruža usluge sportske poduke, rekreacije i kineziterapije te uvjete korištenja aplikacije na adresi qmtraining.eu (u daljnjem tekstu: „Aplikacija“).\n'
    'Kontakt Pružatelja usluga: qualitymovementtraining@gmail.com, +385 91 442 4418.\n'
    '\n'
    'Članak 2.\n'
    'Pružatelj usluga pruža usluge individualnih, poluindividualnih i grupnih treninga, kineziterapije i treninga na reformeru u svom poslovnom prostoru te osigurava korištenje prostora, sportskih naprava i opreme potrebne za održavanje tih treninga.\n'
    'U Aplikaciji Korisnik rezervira i otkazuje termine, prati svoju članarinu i uplate, vodi svoj karton i dnevnik treninga te šalje poruke treneru. Online programi treninga uređuju se i Ugovorom o pretplati.\n'
    '\n'
    'Članak 3.\n'
    'Korisnik usluga može biti fizička ili pravna osoba; račun u Aplikaciji otvara se za svaku osobu koja trenira. Maloljetna osoba može koristiti usluge uz pristanak roditelja odnosno drugog zakonskog zastupnika, koji se daje Pružatelju usluga osobno u dvorani. Osoba mlađa od 16 godina ne može sama otvoriti račun u Aplikaciji.\n'
    'Za otvaranje računa Korisnik daje ime, e-mail adresu i lozinku te potvrđuje e-mail adresu putem poveznice koju primi. Korisnik odgovara za točnost i ažurnost svojih podataka; važećima se smatraju podaci koje je Korisnik zadnje unio.\n'
    'Korisnik je dužan čuvati svoju lozinku i ne smije svoj račun ustupiti drugoj osobi. O svakoj zlouporabi računa Korisnik je dužan bez odgode obavijestiti Pružatelja usluga.\n'
    'Radi sigurnog vježbanja Pružatelj usluga može od Korisnika zatražiti podatke o zdravstvenom stanju, kao što su bolesti, ranije ozljede, ograničenja, terapija te životne i sportske navike. Način obrade tih podataka opisan je u Obavijesti o zaštiti osobnih podataka.\n'
    '\n'
    'II. CJENIK, ČLANARINA I PLAĆANJE\n'
    '\n'
    'Članak 4.\n'
    'Cijene usluga utvrđene su cjenikom koji je objavljen u Aplikaciji i u poslovnom prostoru Pružatelja usluga, a primjenjuje se cjenik koji je na snazi u vrijeme uplate.\n'
    'Pružatelj usluga ovlašten je mijenjati cjenik. O izmjenama obavještava Korisnike objavom u Aplikaciji, a na postojeće Korisnike izmjene primjenjuje najranije 30 dana od dana objave, osim izmjena u korist Korisnika, koje se primjenjuju bez odgode. Korisnik koji ne prihvaća izmjenu može prestati koristiti usluge u skladu s člankom 10.\n'
    '\n'
    'Članak 5.\n'
    'Grupni i poluindividualni treninzi plaćaju se mjesečnom članarinom. Članarina je naknada za korištenje usluga i opreme Pružatelja usluga, a za grupne treninge uključuje broj treninga u mjesecu prema paketu iz cjenika koji je Korisnik odabrao.\n'
    'Članarina vrijedi mjesec dana od dana kada Pružatelj usluga evidentira uplatu, a svaka sljedeća članarina nastavlja se od dana dospijeća prethodne, neovisno o tome je li uplaćena ranije ili kasnije.\n'
    'Ako Korisnik ne plati do dana dospijeća, može još 7 dana rezervirati i trenirati na povjerenje. Treninzi iz tih 7 dana pripadaju mjesecu koji počinje danom dospijeća. Ako Korisnik ne plati ni u tih 7 dana, nove rezervacije nisu moguće dok ne plati.\n'
    'Članarina se plaća na račun Pružatelja usluga; podaci za uplatu i kod za plaćanje prikazuju se prijavljenom Korisniku u Aplikaciji. Plaćanje na drugi način moguće je uz dogovor s trenerom. Pružatelj usluga za svaku uplatu izdaje račun u skladu s propisima.\n'
    '\n'
    'Članak 6.\n'
    'Individualni treninzi, kineziterapija i treninzi na reformeru plaćaju se po broju termina. Termini svake uplate vrijede mjesec dana, do istog dana sljedećeg mjeseca. Neiskorišteni termini nakon tog dana istječu, osim ako ih Pružatelj usluga produlji; Aplikacija Korisnika na to podsjeća prije isteka. Rezervacija napravljena prije isteka ostaje važeća.\n'
    '\n'
    'Članak 7.\n'
    'Ako Korisnik ne plati članarinu ni u tih 7 dana, Pružatelj usluga može otkazati ugovor, a Korisnik je dužan podmiriti sve do tada nepodmirene obveze. U slučaju kašnjenja s plaćanjem Pružatelj usluga ima pravo obračunati zakonsku zateznu kamatu.\n'
    '\n'
    'III. REZERVACIJE I TERMINI\n'
    '\n'
    'Članak 8.\n'
    'Termini se rezerviraju u Aplikaciji, u okviru važeće članarine ili kupljenih termina i do popunjenja mjesta. Termini se objavljuju 4 tjedna unaprijed.\n'
    'Korisnik može otkazati rezervaciju u Aplikaciji najkasnije 4 sata prije početka termina i tada se termin ne računa kao iskorišten. Rezervacija koja nije otkazana na vrijeme računa se kao iskorišten trening, i ako Korisnik ne dođe.\n'
    'Pružatelj usluga može otkazati termin, primjerice zbog spriječenosti trenera, a termin na koji nitko nije prijavljen može se zatvoriti 4 sata prije početka. Termin koji je otkazao Pružatelj usluga ne računa se kao iskorišten.\n'
    '\n'
    'Članak 9.\n'
    'Korisnik ima pravo jednom godišnje zatražiti mirovanje članarine u trajanju od najmanje 14 dana i najviše godine dana, i to iz posebno važnih osobnih razloga kao što su trudnoća, teža bolest ili ozljeda, smrt člana uže obitelji i slično. Za vrijeme mirovanja članarina se produljuje za odobreni broj dana.\n'
    'Ako Pružatelj usluga određeno vrijeme ne može pružati ugovorene usluge niti osigurati odgovarajuću zamjenu, članarina i kupljeni termini produljuju se za odgovarajući broj dana.\n'
    '\n'
    'Članak 10.\n'
    'Korisnik može u bilo kojem trenutku prestati koristiti usluge, bez navođenja razloga, tako da ne obnovi članarinu ili o tome obavijesti Pružatelja usluga. Korisnik nema pravo na povrat već plaćene članarine ili kupljenih termina, ali ih može iskoristiti do isteka njihova razdoblja.\n'
    'Ako je ugovor sklopljen na daljinu, Korisnik koji je potrošač može od njega jednostrano odustati u roku od 14 dana od sklapanja, bez navođenja razloga, izjavom poslanom na qualitymovementtraining@gmail.com. Ako su na njegov zahtjev usluge počele prije isteka tog roka, Korisnik plaća razmjerni dio cijene za usluge pružene do odustanka.\n'
    'Pružatelj usluga može otkazati ugovor s trenutnim učinkom ako se Korisnik ne pridržava ovih Općih uvjeta ili Pravila korištenja dvorane, a Korisnik je tada dužan podmiriti sve do tada nepodmirene obveze.\n'
    'Brisanje računa u Aplikaciji Korisnik može zatražiti na qualitymovementtraining@gmail.com.\n'
    '\n'
    'IV. ZDRAVLJE I SIGURNOST\n'
    '\n'
    'Članak 11.\n'
    'Vježbanje Korisnik obavlja na vlastitu odgovornost. Prije početka korištenja usluga, kao i prije svakog treninga, Korisnik je dužan upoznati trenera sa svakim zdravstvenim stanjem, ozljedom, trudnoćom ili terapijom koje bi mogle utjecati na vrstu i intenzitet vježbanja, a u slučaju dvojbe posavjetovati se s liječnikom.\n'
    'Pružatelj usluga ne odgovara za posljedice netočnih ili prešućenih podataka o zdravstvenom stanju. Time se ne isključuje odgovornost Pružatelja usluga za štetu prouzročenu namjerno ili krajnjom nepažnjom.\n'
    'Upitnik i podaci u kartonu služe prilagodbi treninga i ne zamjenjuju liječnički pregled. Online programe i snimke vježbi Korisnik izvodi bez neposrednog nadzora trenera, u skladu sa svojim mogućnostima.\n'
    '\n'
    'V. APLIKACIJA\n'
    '\n'
    'Članak 12.\n'
    'Aplikacija je namijenjena osobnoj upotrebi Korisnika. Sadržaji u Aplikaciji, kao što su programi treninga, snimke i opisi vježbi te tekstovi, vlasništvo su Pružatelja usluga ili njegovih suradnika i ne smiju se umnožavati, javno objavljivati ni dijeliti s drugima bez njegova pristanka.\n'
    'Poruke treneru služe za pitanja o treninzima i dolascima, a broj poruka i radno vrijeme u kojem trener odgovara navedeni su u Aplikaciji. Poruke nisu namijenjene hitnim slučajevima.\n'
    'Podsjetnici i obavijesti šalju se e-poštom ili kao obavijest na uređaj, ako ih je Korisnik uključio.\n'
    'Pružatelj usluga nastoji da Aplikacija radi bez prekida, ali ne jamči njezinu stalnu dostupnost. Dok Aplikacija nije dostupna, termini se mogu rezervirati i otkazati izravno kod trenera.\n'
    '\n'
    'VI. PRAVILA KORIŠTENJA DVORANE\n'
    '\n'
    '– dvorana se može koristiti samo za vježbanje;\n'
    '– nalog ili opomenu osoblja Korisnik je dužan poslušati;\n'
    '– Pružatelj usluga nije odgovoran za dragocjenosti Korisnika;\n'
    '– nakon korištenja utege i ostalu opremu potrebno je uvijek vratiti na mjesto s kojeg su uzeti;\n'
    '– ne smije se vikati ili vrištati u dvorani;\n'
    '– ne smiju se bacati utezi niti nepravilno rukovati opremom;\n'
    '– u dvorani se može koristiti samo obuća za dvoransko vježbanje;\n'
    '– nakon korištenja Korisnik je dužan obrisati i osušiti sprave koje je koristio;\n'
    '– nije dopušteno snimati ni fotografirati druge korisnike bez njihova dopuštenja;\n'
    '– strogo je zabranjeno unošenje alkohola, droga i dopinga u dvoranu te pušenje u prostorijama dvorane; Korisnik koji dvoranu koristi pod utjecajem alkohola, droga ili dopinga bit će udaljen iz dvorane;\n'
    '– Korisnik koji je u dvorani bio nasilan ili je nekome prijetio bit će odmah udaljen iz dvorane i isključen iz članstva;\n'
    '– ako Korisnik prekrši bilo koje od navedenih pravila, Pružatelj usluga može otkazati ugovor s trenutnim učinkom.\n'
    '\n'
    'VII. ZAVRŠNE ODREDBE\n'
    '\n'
    'Članak 13.\n'
    'Prigovor Korisnik može uputiti pisanim putem na qualitymovementtraining@gmail.com ili osobno u poslovnom prostoru Pružatelja usluga. Pružatelj usluga potvrdit će primitak prigovora i na njega odgovoriti u roku od 15 dana od dana primitka.\n'
    '\n'
    'Članak 14.\n'
    'Pružatelj usluga može izmijeniti ove Opće uvjete. Izmjene objavljuje u Aplikaciji najmanje 30 dana prije nego što stupe na snagu, osim izmjena u korist Korisnika. Korisnik koji ne prihvaća izmjene može prestati koristiti usluge u skladu s člankom 10.\n'
    '\n'
    'Članak 15.\n'
    'Na odnose između Pružatelja usluga i Korisnika primjenjuje se pravo Republike Hrvatske. Sporove strane nastoje riješiti sporazumno, a ako u tome ne uspiju, nadležan je stvarno nadležni sud u Zagrebu, osim ako je za Korisnika koji je potrošač zakonom propisana drukčija nadležnost.\n'
    '\n'
    'Otvaranjem računa u Aplikaciji ili potpisom ovih Općih uvjeta Korisnik potvrđuje da je pročitao/la i razumio/la Opće uvjete i Pravila korištenja dvorane te ih prihvaća. Za maloljetnog Korisnika Opće uvjete prihvaća njegov zakonski zastupnik.'
)
PRAVNO_UGOVOR = (
    'UGOVOR O PRETPLATI NA ONLINE PROGRAME QMOVE\n'
    'QUALITY MOVEMENT TRAINING d.o.o.\n'
    '\n'
    'Primjenjuje se od 6. prosinca 2026.\n'
    '\n'
    'Članak 1.\n'
    'Ovim Ugovorom o pretplati (u daljnjem tekstu: „Ugovor“) uređuju se uvjeti pretplate na online programe treninga QMove u aplikaciji na adresi qmtraining.eu (u daljnjem tekstu: „Aplikacija“) između društva QUALITY MOVEMENT TRAINING d.o.o., s poslovnim prostorom na adresi Virovska ulica 1, 10040 Zagreb (u daljnjem tekstu: „Pružatelj usluga“), i korisnika koji pretplatu sklopi (u daljnjem tekstu: „Korisnik“).\n'
    'Na sve što ovim Ugovorom nije uređeno primjenjuju se Opći uvjeti poslovanja Pružatelja usluga (Uvjeti korištenja).\n'
    '\n'
    'Članak 2.\n'
    'Pretplata daje pristup online programima, snimkama i opisima vježbi te drugim sadržajima razine pretplate (START, PRO ili ELITE) koju Korisnik odabere, kako su opisani u Aplikaciji u trenutku sklapanja Ugovora.\n'
    'Pružatelj usluga može dopunjavati i mijenjati sadržaj programa, zadržavajući bitna obilježja odabrane razine.\n'
    '\n'
    'Članak 3.\n'
    'Cijena pretplate je cijena odabrane razine i razdoblja (mjesečno ili godišnje) iz cjenika objavljenog u Aplikaciji, kako je istaknuta prije plaćanja.\n'
    'Pretplata se plaća unaprijed, putem pružatelja usluga plaćanja Stripe. Podatke o kartici obrađuje Stripe; Pružatelj usluga ih ne vidi i ne pohranjuje. Pružatelj usluga za svako plaćanje izdaje račun u skladu s propisima.\n'
    '\n'
    'Članak 4.\n'
    'Pretplata počinje kada plaćanje uspije i obnavlja se automatski za isto razdoblje, dok je Korisnik ne otkaže.\n'
    'O promjeni cijene Pružatelj usluga obavještava Korisnika najmanje 30 dana prije obnove na koju se promjena odnosi. Korisnik koji ne prihvaća novu cijenu može otkazati pretplatu prije te obnove.\n'
    '\n'
    'Članak 5.\n'
    'Korisnik može otkazati pretplatu u bilo kojem trenutku u Aplikaciji, na stranici Moja članarina, ili porukom na qualitymovementtraining@gmail.com. Otkaz djeluje na kraju plaćenog razdoblja, a do tada Korisnik zadržava pristup sadržajima. Za neiskorišteni dio plaćenog razdoblja novac se ne vraća, osim u slučaju iz članka 6.\n'
    'Pružatelj usluga može otkazati pretplatu ako Korisnik krši ovaj Ugovor ili Opće uvjete, primjerice ako pristup ili sadržaje dijeli s drugima.\n'
    '\n'
    'Članak 6.\n'
    'Korisnik koji je potrošač ima pravo jednostrano raskinuti Ugovor u roku od 14 dana od dana sklapanja, bez navođenja razloga, jasnom izjavom poslanom na qualitymovementtraining@gmail.com.\n'
    'Ako je na izričit zahtjev Korisnika pristup sadržajima počeo prije isteka tog roka, Korisnik koji raskine Ugovor plaća razmjerni dio cijene za razdoblje do raskida. Ostatak plaćenog iznosa Pružatelj usluga vraća na isto sredstvo plaćanja najkasnije 14 dana od dana primitka izjave o raskidu.\n'
    '\n'
    'Članak 7.\n'
    'Online treninge Korisnik izvodi bez neposrednog nadzora trenera, na vlastitu odgovornost i u skladu sa svojim mogućnostima. Korisnik sa zdravstvenim tegobama, ozljedom ili u trudnoći prije početka treba se posavjetovati s liječnikom, a vježbanje prekinuti ako osjeti bol ili nelagodu. Odgovornost Pružatelja usluga uređena je Općim uvjetima.\n'
    '\n'
    'Članak 8.\n'
    'Na Ugovor se primjenjuje pravo Republike Hrvatske. Prigovori i sporovi rješavaju se na način propisan Općim uvjetima.\n'
    'Ugovor se sklapa na hrvatskom jeziku. Korisnik ga prihvaća označavanjem polja prije plaćanja, čime potvrđuje da je pročitao/la i prihvaća ovaj Ugovor i Opće uvjete.'
)
PRAVNO_PRIVATNOST = (
    'OBAVIJEST O ZAŠTITI OSOBNIH PODATAKA\n'
    'QUALITY MOVEMENT TRAINING d.o.o.\n'
    '\n'
    'Primjenjuje se od 6. prosinca 2026.\n'
    '\n'
    'Ovdje piše koje tvoje osobne podatke obrađujemo kad koristiš naše usluge i aplikaciju qmtraining.eu, zašto, koliko dugo ih čuvamo i koja su tvoja prava.\n'
    '\n'
    '1. Tko je voditelj obrade\n'
    'QUALITY MOVEMENT TRAINING d.o.o., s poslovnim prostorom na adresi Virovska ulica 1, 10040 Zagreb.\n'
    'Za sva pitanja i zahtjeve o osobnim podacima piši na qualitymovementtraining@gmail.com.\n'
    '\n'
    '2. Koje podatke obrađujemo\n'
    '– podatke računa: ime i prezime, e-mail adresu, lozinku (spremljenu samo u šifriranom obliku iz kojeg se ne može pročitati), spol, datum rođenja i broj telefona, ako ih uneseš;\n'
    '– članarinu i uplate: planove, uplate koje trener evidentira, datume dospijeća te kupljene i iskorištene termine;\n'
    '– rezervacije i treninge: rezervirane i otkazane termine, dolaske i dnevnik treninga (vježbe, serije, opterećenja, osvrti);\n'
    '– karton: odgovore iz upitnika, uključujući zdravstvena pitanja, ograničenja i bolove koje upišeš, nalaze i dokumente koje priložiš, visinu, tjelesnu masu, dokumente o sastavu tijela i fotografije napretka;\n'
    '– poruke koje razmjenjuješ s trenerom;\n'
    '– ako uključiš obavijesti na uređaj, adresu koju za njih stvori tvoj preglednik;\n'
    '– tehničke podatke, kao što su IP adresa i podaci o zahtjevima, koje koristimo za zaštitu od zlouporabe i u zapisima poslužitelja.\n'
    '\n'
    '3. Zašto i na kojoj osnovi\n'
    '– Račun, rezervacije, članarine, uplate, poruke, karton i dnevnik treninga obrađujemo jer su potrebni za pružanje usluga koje si ugovorio/la (članak 6. stavak 1. točka (b) Opće uredbe o zaštiti podataka).\n'
    '– Podatke o zdravlju (upitnik, ograničenja, nalazi, sastav tijela, fotografije napretka) obrađujemo samo uz tvoju izričitu privolu (članak 9. stavak 2. točka (a) Opće uredbe), koju daješ u upitniku i kada ih sam/a uneseš. Služe da trener prilagodi trening tvom stanju i izbjegne ozljede. Davanje tih podataka nije obavezno. Privolu možeš povući u bilo kojem trenutku, brisanjem podataka u kartonu ili zahtjevom na e-mail, što ne utječe na zakonitost obrade prije povlačenja.\n'
    '– Podsjetnike o članarini i terminima šaljemo jer su dio usluge; obavijesti na uređaj samo ako ih uključiš, a možeš ih isključiti u profilu.\n'
    '– Podatke o uplatama čuvamo i radi računovodstvenih i poreznih obveza (članak 6. stavak 1. točka (c)).\n'
    '– Zaštitu od zlouporabe, zapise poslužitelja i sigurnosne kopije temeljimo na legitimnom interesu da aplikacija bude sigurna i da se podaci ne izgube (članak 6. stavak 1. točka (f)).\n'
    'Ne šaljemo promotivne poruke i ne koristimo tvoje podatke za oglašavanje. Fotografije ili snimke treninga za promociju koristimo samo uz tvoju posebnu privolu.\n'
    'Upitnik automatski predlaže razinu programa, a trener je može promijeniti; to za tebe nema pravnih ni sličnih značajnih učinaka.\n'
    '\n'
    '4. Tko vidi tvoje podatke\n'
    'Tvojim podacima pristupaju treneri koji vode tvoje treninge te osoba koja tehnički održava aplikaciju, i to samo koliko je potrebno za njezin rad. Kada trener radi podrške pregledava aplikaciju onako kako je ti vidiš, to se bilježi.\n'
    'Za rad aplikacije koristimo ove pružatelje usluga, koji podatke obrađuju po našem nalogu:\n'
    '– Scaleway SAS, Francuska: poslužitelj, baza podataka i dnevne sigurnosne kopije;\n'
    '– Cloudflare, Inc.: zaštita i dostava prometa te pohrana datoteka (fotografije i dokumenti);\n'
    '– Resend: slanje e-pošte (potvrda računa, nova lozinka, podsjetnici);\n'
    '– Google, Apple, Mozilla ili Microsoft, ovisno o tvom pregledniku: dostava obavijesti na uređaj, ako ih uključiš;\n'
    '– Stripe: plaćanje putem interneta, kada bude uključeno.\n'
    'Stranica učitava fontove s poslužitelja tvrtke Google, koja pritom vidi tvoju IP adresu.\n'
    'Ako povežeš Google kalendar, aplikacija u tvom Google računu stvara vlastiti kalendar i u njega upisuje tvoje rezervirane termine (naziv, vrijeme i adresu dvorane). Tvoje druge kalendare i događaje ne čita i ne mijenja. Čuvamo samo ono što je za to potrebno: šifrirani ključ za taj pristup, adresu i oznaku tog Google računa te oznaku kalendara koji smo stvorili; ne dijelimo ih ni s kim i ne koristimo ih ni za što drugo. Vezu prekidaš u profilu („Odspoji“) ili u postavkama svog Google računa; ključ tada brišemo. Ako se prijaviš Google računom, Google nam javlja tvoju e-adresu i ime i saznaje da koristiš ovu aplikaciju; tvoju Google lozinku nikad ne vidimo.\n'
    'Neki od tih pružatelja imaju sjedište u SAD-u. Kad se podaci prenose izvan Europskog gospodarskog prostora, prijenos se temelji na zaštitnim mjerama iz Opće uredbe, kao što su Okvir EU-a i SAD-a za privatnost podataka ili standardne ugovorne klauzule Europske komisije.\n'
    'Tvoje podatke ne prodajemo i ne dajemo drugima, osim kad nas na to obvezuje zakon.\n'
    '\n'
    '5. Koliko dugo čuvamo podatke\n'
    '– Podatke računa, kartona, treninga i poruka čuvamo dok imaš račun. Nakon zatvaranja računa brišemo ih, osim podataka koje moramo čuvati po zakonu, kao što su podaci o uplatama u rokovima iz računovodstvenih i poreznih propisa, i podataka potrebnih za uspostavu ili obranu pravnih zahtjeva.\n'
    '– Podatke o zdravlju brišemo i ranije, kada povučeš privolu.\n'
    '– Redovne sigurnosne kopije baze čuvaju se do 30 dana. Pojedine kopije izrađene prije većih izmjena aplikacije mogu se čuvati dulje, zaštićene i samo radi oporavka podataka.\n'
    '– IP adrese za zaštitu od zlouporabe čuvaju se samo u radnoj memoriji, najviše 15 minuta, a zapisi poslužitelja samo koliko je potrebno za sigurnost i otklanjanje grešaka.\n'
    '\n'
    '6. Tvoja prava\n'
    'Imaš pravo na pristup svojim podacima, njihov ispravak i brisanje, ograničenje obrade, prenosivost podataka, prigovor na obradu koja se temelji na legitimnom interesu te pravo povući privolu u bilo kojem trenutku.\n'
    'Većinu podataka možeš sam/a vidjeti i mijenjati u profilu i kartonu. Za sve ostalo piši na qualitymovementtraining@gmail.com; odgovorit ćemo najkasnije u roku od mjesec dana.\n'
    'Ako smatraš da su ti povrijeđena prava, možeš podnijeti pritužbu Agenciji za zaštitu osobnih podataka (AZOP), Selska cesta 136, 10000 Zagreb, azop.hr.\n'
    '\n'
    '7. Kolačići i pohrana u pregledniku\n'
    'Aplikacija koristi samo nužne kolačiće: kolačić prijave i sigurnosni kolačić koji pamti uređaj na kojem si se već prijavio/la, kako nitko ne bi mogao zaključati tvoj račun. U pregledniku pamti i tvoje postavke, kao što je tamna ili svijetla tema. Ne koristimo kolačiće za analitiku ni oglašavanje, pa za njih ne tražimo privolu.\n'
    '\n'
    '8. Maloljetnici\n'
    'Osobe mlađe od 16 godina mogu koristiti aplikaciju samo uz privolu roditelja odnosno zakonskog zastupnika.\n'
    '\n'
    '9. Izmjene\n'
    'Izmjene ove obavijesti objavljujemo na ovoj stranici, a o bitnim izmjenama obavještavamo te u aplikaciji.'
)
CAP_ITEMS = 12   # items per list

# How a text says the size of a group (1.12.2026, the owner: "it should be 8
# everywhere. Lets store this number at only one place"): every page prints
# it as the number (app.py, _with_group; db.group_size), so no text holds a
# number that a change on Termini would leave wrong.
GROUP_TOKEN = "{grupa}"
# A number typed where it may be that size: one with people or places after
# it ("do 8 polaznika", "6 osoba") or with "u grupi". Saved as typed, for it
# may be another service's, and the editor is told of the word (copy_save).
# Never "8 treninga", a paket.
_TYPED_SIZE = re.compile(r"\b\d{1,2}\s+(?:polaznik|osob|ljud|vježbač|sudionik|mjest|u\s+grupi)", re.I)


def typed_size(text: str) -> bool:
    """Whether a text types a number that may be a group's size."""
    return _TYPED_SIZE.search(text) is not None


_FROM = re.compile(r"\bod\s*(?=\d)", re.I)


def as_base(text: str) -> str:
    """A bazna cijena as it is kept: the amounts, never "od" before one
    ("od 30 €" is "30 €"). It is the price that applied on a day, not the
    least it may be."""
    return _FROM.sub("", text)


@dataclass(frozen=True)
class Slot:
    default: str
    max: int        # characters, counted after clean(); CAP for every slot
    label: str      # what the editor sees while editing
    # a number (price.<plan>.amount, addon.*): emptied, its default comes
    # back; any other text stays empty when emptied (20.10.2026)
    required: bool = False


@dataclass(frozen=True)
class ListSlot:
    default: tuple[str, ...]
    max_items: int  # how many items the list may hold
    max_chars: int  # characters per item, counted as for Slot.max
    label: str      # the editor shows it with the item's number ("…: stavka 2")


@dataclass(frozen=True)
class RowsSlot:
    default: tuple[tuple[str, str], ...]
    max_rows: int   # how many rows the table may hold
    max_chars: int  # characters per cell, counted as for Slot.max
    label: str      # the editor shows it with the row's number and the cell's word ("…, red 2: sati")
    cell_labels: tuple[str, str]   # the two cells' words, in the editor's bar


# a new row ("+ Dodaj red", POST /copy/{key} with add=1): these placeholders
# to retype, the hours table's words (the one RowsSlot)
ROW_BLANK = ("dan", "sati")


@dataclass(frozen=True)
class FlagSlot:
    default: bool   # True: shown until someone switches it off
    label: str      # what the editor's toggle stands for ("Najava 1: prikazano")


@dataclass(frozen=True)
class ImageSlot:
    label: str      # what the editor's bar names while a photo goes up ("Najava 1: slika")


# the online tiers' bullets: tier 1's own defaults, and placeholders for 2 and 3
ONLINE_POINTS = ("Program po tvojoj razini", "Video upute za svaku vježbu",
                 "Mjesečni Zoom poziv ili susret s trenerom")

# Reference prices from the owner's Shopify shop (read 6.9.2026). Units are
# the shop's own: most of the business is per trening / per paket, only
# Online is a monthly plan. (amount text, unit). Since 18.10.2026 they are
# the defaults of the price slots (price.<plan>.*, in SLOTS below), which
# the gym owner edits in place: the pages print the slots and nothing else,
# a Stripe Price neither (the templates print the slots alone), so this table is what
# they say until someone edits. The shop's notes under two of them ("8, 12
# ili 16 treninga", "paketi od 5 i 10 tretmana") were price.<plan>.note
# slots until 21.10.2026, lines of those plans' texts since (PLAN_TEXTS).
REFERENCE_PRICES = {
    "grupni": ("60–80", "/ paket"),
    "individualni": ("35", "/ trening"),
    "poluindividualni": ("25", "/ trening"),
    "rehabilitacija": ("50", "/ terapija"),   # kineziterapija and the reformer: the gym owner's
    "reformer": ("40", "/ trening"),          # price list of 1.12.2026, not the shop's
    "online": ("50", "/ mjesečno"),
    "prehrana": ("3", "/ mjesečno"),          # beside the dvorana; its hint has the 5 € beside online
}

# A gym plan's yearly price until the gym owner types one (amount text,
# unit): the defaults of the price.<plan>.year_amount / .year_unit slots of
# every plan but online (21.10.2026), whose three QMove tiers have their
# landing cards' yearly prices (offer.online*.year_price / .year_unit).
YEARLY_PRICE = ("na upit", "")

# The group's pakets on /cjenik, as the gym owner's price list of 1.12.2026
# has them: how many a month, their price, and what that is a training (the
# owner's text too, never worked out here).
PAKET_LINES = {
    8: ("8 treninga mjesečno", "60", "7,50 € po treningu"),
    12: ("12 treninga mjesečno · 3x tjedno", "70", "5,83 € po treningu"),
    16: ("16 treninga mjesečno · 4x tjedno", "80", "5,00 € po treningu"),
}
# A plan's bazna cijena until someone edits it: its price's amounts. The
# group's is its three pakets' own: a range names none of them.
BASE_DEFAULTS = {**{plan: as_base(amount) for plan, (amount, _) in REFERENCE_PRICES.items()},
                 "grupni": " / ".join(price for _, price, _ in PAKET_LINES.values())}
# /cjenik's cards, one text each (21.10.2026, the owner: "every tab is one big
# text cell except the number"): the cjenik.<plan>.text slot of a gym plan,
# cjenik.online.<tier>.text of each QMove programme, which start alike. A
# list of lines from the morning of 1.12.2026, with a note a plan; that
# evening the cards came back, for the owner had wanted the price list's
# numbers and not its looks. Each is the plan's lines, then how it is paid:
# a plan paid to the account says that, the online ones nothing (their
# confirmation does), poluindividualni whom to ask.
PLAN_TEXTS = {
    "grupni": f"Satni termini u malim grupama do {GROUP_TOKEN} polaznika — rezerviraš u rasporedu.",
    "individualni": "Rad 1:1 s trenerom, termini po dogovoru.",
    "poluindividualni": "Trening u dvoje ili troje — pola puta između grupe i 1:1.",
    "rehabilitacija": "Programi povratka nakon ozljede, 1:1 stručno vođeni.",
    "reformer": "Trening na reformeru 1:1 s trenerom, po tvojoj mjeri.",
}
PLAN_TEXT_ONLINE = "Programi po tvojoj razini, s video uputama — gdje god jesi."
PLAN_TEXT_END = "Za upis se javi treneru u dvorani."
PLAN_TEXT_END_PAID = "Plaća se na račun; trener ga aktivira kad uplata stigne."
# A plan's name on the pages where it is a slot (plan.<plan>.name) starts as
# PLAN_LABELS', but for the one his list writes out.
PLAN_NAMES = {**PLAN_LABELS, "reformer": "Trening na reformeru"}


def _plan_word(plan: str) -> str:
    """A plan's key as the editor's bar says it: kineziterapija keeps its
    old key (models.SESSION_KINDS)."""
    return "kineziterapija" if plan == "rehabilitacija" else plan

# MojiMakrosi (the prehrana app) as a monthly add-on, as the owner set it on
# 5.10.2026: cheaper beside a plan in the dvorana, dearer for online-only
# clients. The defaults of the addon.* slots (below), which the prehrana
# plan's hint on /moja-clanarina prints ("3 € uz dvoranu, 5 € uz online",
# _plan_price.html): one slot per number. No landing card carries an add-on
# line (the gym's since 20.10.2026, the QMove tiers' since 21.10.2026).
MOJIMAKROSI_ADDON = {"dvorana": "3", "online": "5"}

# The online-trening upitnik (/upitnik, 26.10.2026): the gym owner's final
# version. Its four parts' headings are slots (upitnik.part<n>.h, in SLOTS
# below), as are its title, intro, yes / no, the consent, the buttons and
# the pain sentence. Its questions are rows since 26.10.2026
# (models.UpitnikQuestion; UPITNIK_DEFAULT_QUESTIONS and the rest below).
UPITNIK_PARTS = ("Dio 1: Tvoj cilj i raspored", "Dio 2: Tvoje iskustvo i navike (ocijeni od 1 do 10)",
                 "Dio 3: Dodatno o tebi", "Dio 4: Zdravlje i sigurnost")


# The guide through the training (29.10.2026, the owner: "a guide through
# the training", shown "without the emojis, designed with the same qmt
# design skill … for now put it before the questionnaire. This should
# again be editable text which Amir can change as he likes"): the gym
# owner's (Amir Šoša's) introduction, /upitnik's first screen and /vodic
# (_vodic.html prints it in both places; the first sign-up and the first
# payment are to lead to it later). Eleven sections, each the same four
# slots (VODIC_PARTS), so the editor finds one shape everywhere:
# vodic.<n>.h, the heading; vodic.<n>.text, lines under it; vodic.<n>.points,
# a list (a ListSlot, up to 12: the offer cards' bullets); vodic.<n>.after,
# lines under the list. Any of them may be empty, and an empty one prints
# nothing for a reader (no heading, no list). Then the guide's title and
# its button (vodic.title, vodic.cta, in SLOTS below). His emoji are gone,
# his bullet marks ("✅ 🔹 🔴") with them: the list's own dots replace them.
# His consent line ("Pristajem …") is not here: the questionnaire asks it
# at its end (upitnik.consent).
def _section(h: str = "", text: str = "", points: tuple[str, ...] = (), after: str = "") -> dict:
    """One section of the guide as it starts: its four slots' defaults."""
    return {"h": h, "text": text, "points": points, "after": after}


VODIC_SECTIONS = (
    _section(text="Trening nije samo niz vježbi. To je proces razumijevanja vlastitog tijela, svojih navika i "
                  "ciljeva.\n"
                  "Ova aplikacija osmišljena je kako bi ti pružila jasnoću, strukturu i podršku, bez zbunjujućih "
                  "mitova, bez pretjerivanja i bez ekstremnih pristupa.\n"
                  "Sve što vidiš ovdje (treninzi, prehrana, izazovi, savjeti i edukacija) temelji se na godinama "
                  "iskustva u radu s ljudima koji žele stvarnu, dugoročnu promjenu."),
    _section("Tko sam ja?",
             "Moje ime je Amir Šoša.\n"
             "Po struci sam kineziolog, kineziterapeut i fitness trener.\n"
             "U trenerskom poslu sam preko 20 godina, a u fitnessu i rehabilitaciji 15 godina. Radio sam s "
             "rekreativcima, sportašima i osobama s posebnim potrebama pokreta.\n"
             "Specijalizirao sam se za:",
             ("Funkcionalni pokret", "Zdravlje kralježnice", "Individualizirani trening",
              "Praktična rješenja za svakodnevni život, uključujući pomoć kod bolova u leđima")),
    _section("Zašto je ova aplikacija drugačija?",
             "Ovdje nećeš pronaći „instant” rješenja niti prazna obećanja.\n"
             "Pronaći ćeš smislene treninge, konkretne upute, realan pristup i podršku na svakom koraku.\n"
             "Ovo je tvoj vodič za:",
             ("Kretanje bez boli", "Jače, funkcionalnije tijelo", "Dosljednost u vježbanju",
              "Trening koji se uklapa u tvoj život, a ne obrnuto")),
    _section("Spreman/spremna za početak?",
             "Ako si tu, znači da želiš više od samog „vježbanja”. Želiš razumjeti svoje tijelo i naučiti "
             "trenirati pametno, ne samo naporno. To je prvi i najvažniji korak.\n"
             "Rezultati dolaze kad je sustav dobar, a ovaj je sustav stvoren upravo za to."),
    _section("Prije nego što počneš vježbati",
             "Tvoje zdravlje i sigurnost su nam na prvom mjestu. Prije početka preporučujemo sportsko-medicinski "
             "pregled kako bi bio/bila siguran/sigurna da možeš trenirati bez ograničenja. Nije uvjet za korištenje "
             "aplikacije, ali je preporuka za tvoje dobro.\n"
             "Crvene zastave koje ne smiješ ignorirati. Odmah prekini trening ako osjetiš:",
             ("Bol u zglobovima tijekom vježbanja", "Oštru bol u mišiću",
              "Bol ili pritisak u prsima, ili nedostatak zraka",
              "Hladan znoj, vrtoglavicu, mučninu ili zujanje u ušima"),
             "Ako se bilo što od ovoga pojavi, nemoj ignorirati i obrati se liječniku ili stručnjaku. Ova "
             "aplikacija ne zamjenjuje stručnu procjenu uživo, već ti pruža najbolje moguće smjernice."),
    _section("Razine treninga i kako ih koristiti",
             "Ovisno o rezultatima upitnika, bit ćeš usmjeren/a u jedan od tri programa:",
             ("Početni: za one koji tek počinju ili se vraćaju nakon duže pauze",
              "Srednji: za osobe s umjerenom razinom kondicije i iskustva",
              "Napredni: za one koji već redovito treniraju i žele više izazova")),
    _section("Okvirna preporuka učestalosti",
             points=("Početni: 2-3 puta tjedno", "Srednji: 3-4 puta tjedno", "Napredni: 4-5 puta tjedno"),
             after="Ovo su preporuke. Program se prilagođava tvom rasporedu, pa ako imaš manje vremena, svoje mjesto "
                   "imaš i u programu QMove 2x60."),
    _section("U svakom treningu pronaći ćeš 2 videa",
             points=("Uvodni video: objašnjava kako se trening provodi, na što paziti i koje su sigurnosne "
                     "smjernice.",
                     "Trening video: prikazuje cijeli trening sa smanjenim brojem ponavljanja, uz detaljno "
                     "objašnjenje svake vježbe."),
             after="Prije svakog treninga uvijek prvo pogledaj uvodni video. Tako ćeš znati što te čeka i izbjeći "
                   "nepotrebne greške."),
    _section("Važna smjernica",
             "Ako nisi siguran/a gdje pripadaš ili te aplikacija smjesti između razina, uvijek je bolje krenuti s "
             "prethodnom razinom i napraviti kvalitetnu bazu.\n"
             "Cilj nije brzina, već dosljednost i kontinuitet.\n"
             "Polagani, pametni napredak donosi dugoročne rezultate."),
    _section("Preporučeni vodiči",
             "Prije prvog treninga pogledaj dva kratka vodiča:",
             ("ABC of Fitness: osnove treninga (oko 10-15 minuta)", "ABC of Nutrition: osnove prehrane"),
             "Nisu obavezni, ali će ti uštedjeti puno vremena i zbunjenosti."),
    _section("Ispuni anketni upitnik",
             "Upitnik će nam pomoći da te smjestimo u najprikladniji program: početni, srednji ili napredni.\n"
             "Tvoji odgovori ostaju povjerljivi, a rezultat automatski otvara odgovarajuće treninge.\n"
             "Kad završiš upitnik, aplikacija će te usmjeriti dalje."),
)
# a section's four slots, vodic.<n>.<part>, and each one's word in the
# editor's bar after the section's number ("Vodič 5: naslov"; a list's
# item gets its number after it, "Vodič 5: stavka 2")
VODIC_PARTS = {"h": "naslov", "text": "tekst", "points": "stavka", "after": "tekst ispod popisa"}


SLOTS: dict[str, Slot | ListSlot | RowsSlot | FlagSlot | ImageSlot] = {
    # ---- landing: hero ----
    "hero.kicker": Slot("Zagreb · Dubrava", CAP, "Mala oznaka iznad naslova"),
    "hero.h1a": Slot("Kvaliteta pokreta", CAP, "Naslov, bijeli red"),
    "hero.h1b": Slot("prije svega", CAP, "Naslov, crveni red"),
    # lines under the headline, none until the editor adds one (20.10.2026)
    "hero.extra": ListSlot((), CAP_ITEMS, CAP, "Naslovnica: dodatni tekst"),
    # ---- landing: the photo card ----
    "stage.title": Slot("Dvorana u Dubravi", CAP, "Naslov na fotografiji"),
    "stage.text": Slot("Jedan prostor za sve — grupni treninzi, individualni rad i kineziterapija, "
                       "s trenerom koji te poznaje.", CAP, "Tekst na fotografiji (nije na mobitelu)"),
    "stage.chip1": Slot(f"do {GROUP_TOKEN} polaznika", CAP, "Oznaka na fotografiji, lijeva"),
    "stage.chip2": Slot("07–20 h", CAP, "Oznaka na fotografiji, desna"),
    # ---- landing: the offer ----
    "offer.kicker": Slot("Ponuda", CAP, "Mala oznaka iznad ponude"),
    "offer.h2": Slot("Odaberi kako treniraš", CAP, "Naslov ponude"),
    # three tiers of the online plan. Tier 1's monthly price is the online
    # plan's own (the price.online.* slots); every other price is text until
    # a plan exists for it. The "Mjesečno / Godišnje" switch under the
    # cards shows one price per card. Each card is a tier of the online
    # plan (models.ONLINE_TIER_SLOTS, 20.10.2026) and its title is the
    # tier's name everywhere in the app: /clanarine's selects and flash,
    # the Paket fact on /moja-clanarina (online_tier_names below).
    # No MojiMakrosi line on the tiers since 21.10.2026 (the owner: "lets
    # leave out the moji makrosi out of here completely"): their add-on
    # words and switches (offer.online*.addon / .addon_unit / .addon_on,
    # 20.10.2026) left the registry, with no migration: a site_copy row a
    # removed key left behind is never read. Their amount, addon.online
    # (below), prints in the prehrana plan's hint alone now.
    # .extra: the tier's lines under its bullets, none until the editor adds
    # one (20.10.2026).
    "offer.online.title": Slot("QMove START", CAP, "Online 1: naziv"),
    "offer.online.lead": Slot("Treniraj gdje god jesi.", CAP, "Online 1: podnaslov"),
    "offer.online.points": ListSlot(ONLINE_POINTS, CAP_ITEMS, CAP, "Online 1: stavka"),
    "offer.online.extra": ListSlot((), CAP_ITEMS, CAP, "Online 1: dodatni tekst"),
    "offer.online.year_price": Slot("na upit", CAP, "Online 1: godišnja cijena"),
    "offer.online.year_unit": Slot("", CAP, "Online 1: uz godišnju cijenu"),
    "offer.online2.title": Slot("QMove PRO", CAP, "Online 2: naziv"),
    "offer.online2.lead": Slot("Treniraj gdje god jesi.", CAP, "Online 2: podnaslov"),
    "offer.online2.points": ListSlot(ONLINE_POINTS, CAP_ITEMS, CAP, "Online 2: stavka"),
    "offer.online2.extra": ListSlot((), CAP_ITEMS, CAP, "Online 2: dodatni tekst"),
    "offer.online2.price": Slot("na upit", CAP, "Online 2: mjesečna cijena"),
    "offer.online2.unit": Slot("", CAP, "Online 2: uz mjesečnu cijenu"),
    "offer.online2.year_price": Slot("na upit", CAP, "Online 2: godišnja cijena"),
    "offer.online2.year_unit": Slot("", CAP, "Online 2: uz godišnju cijenu"),
    "offer.online3.title": Slot("QMove ELITE", CAP, "Online 3: naziv"),
    "offer.online3.lead": Slot("Treniraj gdje god jesi.", CAP, "Online 3: podnaslov"),
    "offer.online3.points": ListSlot(ONLINE_POINTS, CAP_ITEMS, CAP, "Online 3: stavka"),
    "offer.online3.extra": ListSlot((), CAP_ITEMS, CAP, "Online 3: dodatni tekst"),
    "offer.online3.price": Slot("na upit", CAP, "Online 3: mjesečna cijena"),
    "offer.online3.unit": Slot("", CAP, "Online 3: uz mjesečnu cijenu"),
    "offer.online3.year_price": Slot("na upit", CAP, "Online 3: godišnja cijena"),
    "offer.online3.year_unit": Slot("", CAP, "Online 3: uz godišnju cijenu"),
    # ---- landing: the gym, a quieter section below the online tiers ----
    # Its cards are rows since 20.10.2026, not slots (GYM_CARD_* below); the
    # section's kicker and heading stay slots.
    "gym.kicker": Slot("Dvorana", CAP, "Mala oznaka iznad dvorane"),
    "gym.h2": Slot("Treninzi u dvorani", CAP, "Naslov: dvorana"),
    # ---- landing: what was still a literal until 25.11.2026 (the owner:
    # "If there is a place where he is not allowed to change text, lets
    # allow it"): the featured card's chip, the price's place while a guest
    # sees no prices, the buttons that follow the visitor (a member's
    # "Odaberi plan →", a guest's "Registriraj se →" while registration is
    # open, else "Javi nam se →", a gym card without plans' too; the owner
    # of the plan gets its door, app.door.* below), and the gallery's
    # caption. Not slots: the studio's address, phone and email (each the
    # text of the link it opens: the map, tel:, mailto:) ----
    "landing.offer.featured": Slot("Najpopularnije", CAP, "Početna · ponuda: oznaka istaknute kartice"),
    # in a price's place (PUBLIC_PRICES=off), which keeps the cards' feet level: required
    "landing.offer.no_prices": Slot("Cijene nakon prijave", CAP, "Početna · ponuda: umjesto cijene, dok ih gost ne vidi",
                                    required=True),
    "landing.cta.choose": Slot("Odaberi plan →", CAP, "Početna · ponuda: gumb za člana", required=True),
    "landing.cta.signup": Slot("Registriraj se →", CAP, "Početna · ponuda: gumb za gosta (otvorena registracija)",
                               required=True),
    "landing.cta.contact": Slot("Javi nam se →", CAP, "Početna · ponuda: gumb Javi nam se", required=True),
    "landing.gallery.kicker": Slot("Galerija", CAP, "Početna · galerija: mala oznaka"),
    "landing.gallery.title": Slot("Iz dvorane", CAP, "Početna · galerija: naslov", required=True),
    # ---- prices: every price the site shows (no Stripe Price overrides them) ----
    # Per plan its amount and unit, the defaults REFERENCE_PRICES above: the
    # landing prints them on a card (Individualno's muted line two more
    # plans'), /moja-clanarina on the plan's card, with or without a Stripe
    # Price for the plan (app.py). Beside them, for every plan but online,
    # its yearly amount and unit (21.10.2026; YEARLY_PRICE: "na upit"): its
    # card's yearly price on /cjenik, and on the
    # landing the yearly price of the gym card the plan prices (its first
    # plan: Dvorana's grupni, Individualno's individualni), one number, one
    # slot. The amounts are required (a number: emptied, its default comes
    # back); the units are free text, which an editor may empty. No note
    # under a price since 21.10.2026 (a card's one text, cjenik.<plan>.text).
    **{f"price.{plan}.{part}": Slot(text, CAP, f"Cijena · {_plan_word(plan)}: {label}", required=part in ("amount", "year_amount"))
       for plan, row in REFERENCE_PRICES.items()
       for part, label, text in zip(("amount", "unit", "year_amount", "year_unit"),
                                    ("iznos", "jedinica", "godišnji iznos", "godišnja jedinica"),
                                    row + (YEARLY_PRICE if plan != "online" else ()))},
    # the words before a plan's price in a gym card's line of its other
    # plans (Individualno's "u dvoje ili troje 25 € / trening ·
    # kineziterapija 50 € / terapija", landing.html, plan_note), free
    # text the gym owner retypes there since 20.10.2026; the number stays
    # the plan's amount slot. Only these two: they are the plans a card has
    # after its first (GYM_CARD_EXAMPLES), and nothing edits a card's plans.
    "price.poluindividualni.word": Slot("u dvoje ili troje", CAP, "Cijena · poluindividualni: tekst ispred iznosa"),
    "price.rehabilitacija.word": Slot("kineziterapija", CAP, "Cijena · kineziterapija: tekst ispred iznosa"),
    # the MojiMakrosi add-on's amount in €, beside the dvorana and beside
    # online: printed only in the prehrana plan's hint on /moja-clanarina
    # ("3 € uz dvoranu, 5 € uz online", _plan_price.html), on no landing
    # card since 21.10.2026 (the gym's since 20.10.2026); numbers, so required
    "addon.online": Slot(MOJIMAKROSI_ADDON["online"], CAP, "MojiMakrosi dodatak uz online (€)", required=True),
    "addon.dvorana": Slot(MOJIMAKROSI_ADDON["dvorana"], CAP, "MojiMakrosi dodatak uz dvoranu (€)", required=True),
    # ---- the bazna cijena beside every price (23.11.2026; BASE_OF below) ----
    # The words printed before every base amount ("Bazna cijena na 10.9.2026.: 50 €",
    # the template puts the colon after them), then each price's base:
    # per plan its amount's (default BASE_DEFAULTS) and, but for online,
    # its yearly amount's ("na upit", as the yearly amount); each QMove
    # tier's typed prices' ("na upit", as they are); the add-on's two
    # amounts' (theirs). All numbers, so required: emptied, the default
    # comes back. Migration 8a67c43d0bb4 started every base the gym owner
    # had typed a price for at that price's text.
    "price.base_label": Slot("Bazna cijena na 10.9.2026.", CAP, "Bazna cijena na 10.9.2026.: natpis uz svaku cijenu", required=True),
    # QMove START, PRO and ELITE (1.12.2026, the owner: "change the bazna
    # cijena date … to 1.12.2026. since that is the date when these are
    # released"): base_label below says which prices it stands by
    "price.base_label_online": Slot("Bazna cijena na 1.12.2026.", CAP,
                                    "Bazna cijena na 1.12.2026.: natpis uz cijene QMove programa", required=True),
    **{f"price.{plan}.{part}": Slot(text, CAP, f"Cijena · {_plan_word(plan)}: {label}", required=True)
       for plan, row in REFERENCE_PRICES.items()
       for part, label, text in (("base", "bazni iznos", BASE_DEFAULTS[plan]),
                                 *((("year_base", "bazni godišnji iznos", YEARLY_PRICE[0]),) if plan != "online" else ()))},
    "offer.online.year_base": Slot("na upit", CAP, "Online 1: bazna godišnja cijena", required=True),
    "offer.online2.base": Slot("na upit", CAP, "Online 2: bazna mjesečna cijena", required=True),
    "offer.online2.year_base": Slot("na upit", CAP, "Online 2: bazna godišnja cijena", required=True),
    "offer.online3.base": Slot("na upit", CAP, "Online 3: bazna mjesečna cijena", required=True),
    "offer.online3.year_base": Slot("na upit", CAP, "Online 3: bazna godišnja cijena", required=True),
    "addon.online.base": Slot(MOJIMAKROSI_ADDON["online"], CAP, "MojiMakrosi dodatak uz online: bazna cijena (€)",
                              required=True),
    "addon.dvorana.base": Slot(MOJIMAKROSI_ADDON["dvorana"], CAP, "MojiMakrosi dodatak uz dvoranu: bazna cijena (€)",
                               required=True),
    # ---- landing: aktualno: rows since 18.10.2026, not slots (ANNOUNCEMENT_* below) ----
    # ---- landing: info ----
    "info.hours.h": Slot("Radno vrijeme", CAP, "Naslov: radno vrijeme"),
    # the hours as rows (20.10.2026; six fixed slots info.hours.d1 … t3
    # until migration 1a7c144b582a folded them in): days and hours per row
    "info.hours.rows": RowsSlot((("pon · sri · čet · pet", "07:00 – 20:00"), ("uto", "individualni termini"),
                                 ("sub · ned", "zatvoreno")), CAP_ITEMS, CAP, "Radno vrijeme", ("dani", "sati")),
    # lines under the hours' table and under the contact rows, none until
    # the editor adds one (20.10.2026)
    "info.hours.extra": ListSlot((), CAP_ITEMS, CAP, "Radno vrijeme: dodatni tekst"),
    "info.where.h": Slot("Gdje smo", CAP, "Naslov: adresa"),
    "info.contact.h": Slot("Kontakt", CAP, "Naslov: kontakt"),
    "info.contact.extra": ListSlot((), CAP_ITEMS, CAP, "Kontakt: dodatni tekst"),
    "footer": Slot("© Quality Movement Training, Zagreb", CAP, "Podnožje"),
    # the legal pages from the landing's foot (6.12.2026)
    "footer.terms": Slot("Uvjeti korištenja", CAP, "Podnožje: poveznica na uvjete korištenja", required=True),
    "footer.privacy": Slot("Zaštita osobnih podataka", CAP, "Podnožje: poveznica na zaštitu podataka", required=True),
    # ---- cjenik: a page of its own, for everyone, since the night of
    # 30.11.2026; since 1.12.2026 with every service of the gym owner's price
    # list (cjenik.html), and no button that pays or books (his decision):
    # its "how" line says where a plan is chosen and who to ask for the
    # rest. The services that are no plan of the app are rows
    # (models.PriceItem, PRICE_ITEM_SLOTS below) ----
    "cjenik.title": Slot("Cjenik", CAP, "Cjenik: naslov", required=True),
    "cjenik.lead": Slot("Grupni treninzi plaćaju se mjesečno. Individualni trening, kineziterapija i trening na "
                        "reformeru kupuju se po broju termina, koji vrijede mjesec dana.", CAP, "Cjenik: uvodna rečenica"),
    "cjenik.how": Slot("Plan biraš na", CAP, "Cjenik: gdje se bira plan, početak", required=True),
    "cjenik.how_plans": Slot("početnoj stranici", CAP, "Cjenik: gdje se bira plan, poveznica", required=True),
    "cjenik.how_other": Slot("Za ostale usluge", CAP, "Cjenik: ostale usluge, početak", required=True),
    "cjenik.how_contact": Slot("javi se treneru", CAP, "Cjenik: ostale usluge, poveznica na kontakt", required=True),
    "cjenik.mine": Slot("✓ Tvoj plan", CAP, "Cjenik: plan koji član ima", required=True),
    "cjenik.featured": Slot("Najpopularnije", CAP, "Cjenik: oznaka istaknute kartice"),
    "cjenik.h.online": Slot("Online treninzi", CAP, "Cjenik: naslov · Online treninzi", required=True),
    "cjenik.h.dvorana": Slot("Usluge u dvorani", CAP, "Cjenik: naslov · Usluge u dvorani", required=True),
    "cjenik.h.edukacija": Slot("Edukacija i e-knjige", CAP, "Cjenik: naslov · Edukacija i e-knjige", required=True),
    # the group's three pakets: a price each, so a number and its base
    **{f"cjenik.grupni{n}.{part}": Slot(text, CAP, f"Cjenik · paket {n}: {label}", required=part in ("price", "base"))
       for n, (name, price, per) in PAKET_LINES.items()
       for part, label, text in (("name", "naziv", name), ("price", "cijena", price),
                                 ("base", "bazna cijena", price), ("per", "po treningu", per))},
    # a card's one text (PLAN_TEXTS above): a gym plan's, then each QMove programme's
    **{f"cjenik.{plan}.text": Slot(f"{line}\n{PLAN_TEXT_END_PAID if plan in PAY_PLANS else PLAN_TEXT_END}", CAP,
                                   f"Cjenik: tekst kartice · {_plan_word(plan)}")
       for plan, line in PLAN_TEXTS.items()},
    **{f"cjenik.online.{tier}.text": Slot(PLAN_TEXT_ONLINE, CAP, f"Cjenik: tekst kartice · online {n}")
       for n, tier in enumerate(ONLINE_TIERS, start=1)},
    # (the list's other note, of the prices marked "od", went on 1.12.2026 with
    # ELITE's: the owner, "remove the comment on the cjenik … The footnote")
    "cjenik.notes": ListSlot(("QMove cijene prikazane su po mjesecu, uz mjesečnu ili godišnju naplatu.",),
                             CAP_ITEMS, CAP, "Cjenik · napomene: stavka"),
    # ---- moja članarina (18.10.2026): the rest of the page's own words ----
    # The plans' names, texts and prices are /cjenik's (above). Since 25.11.2026 the facts' captions, the chips' words,
    # the ledger's headers and the status box's fixed words are slots too
    # (below); its dates and numbers stay code.
    # (.h.plans, the heading "Tvoji planovi" over the plans' cards, left the
    # registry 7.12.2026, the owner: "Below "Moja članarina" lets also remove
    # "Tvoji planovi" completely")
    # Cjenik's two groups (21.10.2026, here until the night of 30.11.2026:
    # the keys stay, for what is edited), each with its Mjesečno / Godišnje
    # switch: the online plan's three QMove tiers, the gym's plans
    "clanarina.h.bills": Slot("Računi", CAP, "Članarina: naslov · Računi"),
    # the card a member without a plan sees instead of his plans' cards; an
    # editor sees it too, under a caption, so its two sentences are in reach
    "clanarina.none.title": Slot("Nemaš aktivnu članarinu — bez nje rezervacija nije moguća.", CAP,
                                 "Članarina: bez plana, prva rečenica"),
    "clanarina.none.text": Slot("Planovi i cijene su u Cjeniku.", CAP,
                                "Članarina: bez plana, druga rečenica"),
    "clanarina.bills.empty": Slot("Još nema zabilježenih uplata.", CAP, "Članarina: nema uplata"),
    # what was still a literal on the page until 25.11.2026, in its order:
    # the title; a plan held's card (its kicker, its chip's words, its
    # facts' captions, its status box's fixed words around its dates, a
    # subscriber's portal and tier switch, a cash member's way onto the
    # card, a lapsed plan's button and line); Cjenik's chip and
    # button; the prehrana plan's hint's words after each add-on amount
    # (_plan_price.html; the amounts are the addon.* slots); the ledger's
    # portal and headers. The card's door is app.door.* (below), the words
    # of the plan's page, the landing's too. Not slots: a chip's "za 3
    # dana" (a count), "16 treninga mjesečno", "3 od 8 u ovom ciklusu", the
    # tier switch's buttons and its confirm's title and text (a count, an
    # amount), and "Ovo vidi član bez članarine:" (the editor's caption)
    "clanarina.h.title": Slot("Moja članarina", CAP, "Članarina: naslov stranice", required=True),
    "clanarina.plan.kicker": Slot("Paket", CAP, "Članarina · plan: mala oznaka iznad naziva"),
    "clanarina.chip.active": Slot("aktivna", CAP, "Članarina · plan: oznaka aktivna"),
    "clanarina.chip.due": Slot("dospijeva", CAP, "Članarina · plan: oznaka dospijeva (prije broja dana)"),
    "clanarina.chip.lapsed": Slot("istekla", CAP, "Članarina · plan: oznaka istekla"),
    "clanarina.chip.spent": Slot("iskorišteno", CAP, "Članarina · plan: oznaka, svi kupljeni termini iskorišteni"),
    "clanarina.chip.cancelling": Slot("otkazana · vrijedi do kraja", CAP, "Članarina · plan: oznaka otkazane pretplate"),
    "clanarina.fact.price": Slot("Cijena", CAP, "Članarina · plan: Cijena", required=True),
    "clanarina.fact.paid": Slot("Uplaćeno", CAP, "Članarina · plan: Uplaćeno", required=True),
    # the three dates as a member reads them (15.12.2026, the owner: "the
    # clanarina should be until 22.12. … and 'sljedeca uplata' should say
    # 'najkasnije do 29.12.2026.' i.e. the end of grace period"): "Vrijedi
    # do" Kraj, where the paid period ends; "Sljedeća uplata" its last day,
    # dospijeće, after "najkasnije do", and before it the payment day where
    # staff set it after Kraj ("15.1.2027., najkasnije do 22.1.2027."). The
    # payment day until then, and dospijeće beside "Vrijedi do"
    "clanarina.fact.next": Slot("Sljedeća uplata", CAP, "Članarina · plan: Sljedeća uplata", required=True),
    "clanarina.fact.latest": Slot("najkasnije do", CAP,
                                  "Članarina · plan: Sljedeća uplata, najkasnije do (ispred datuma dospijeća)"),
    "clanarina.fact.until": Slot("Vrijedi do", CAP, "Članarina · plan: Vrijedi do (kraj razdoblja)", required=True),
    "clanarina.fact.paket": Slot("Paket", CAP, "Članarina · plan: Paket (broj treninga ili razina)", required=True),
    "clanarina.fact.used": Slot("Iskorišteno", CAP, "Članarina · plan: Iskorišteno", required=True),
    # a plan held by termini (30.11.2026): "3 od 5" (code)
    "clanarina.fact.slots": Slot("Preostalo termina", CAP, "Članarina · plan: Preostalo termina", required=True),
    "clanarina.fact.slots_until": Slot("Vrijede do", CAP, "Članarina · plan: Vrijede do (kupljeni termini)",
                                       required=True),
    # staff's "Produlji" (30.11.2026), while the cycle it lengthened is his: "10 dana", "10 dana i 2 treninga" (code)
    "clanarina.fact.extended": Slot("Produljeno za", CAP, "Članarina · plan: Produljeno za", required=True),
    # the status box: each state's fixed words around its dates (since
    # 15.12.2026 "vrijedi do" Kraj and "najkasnije do" dospijeće, above;
    # a lapsed plan said "istekla" its dospijeće until then, the grace week
    # "— članarina vrijedi još do" it, a running plan "vrijedi do" it and
    # "Sljedeću uplatu obavi do" the payment day)
    "clanarina.status.lapsed": Slot("Članarina je vrijedila do", CAP,
                                    "Članarina · stanje: istekla, prije datuma kraja razdoblja"),
    "clanarina.status.restart": Slot("Nova uplata počinje od", CAP, "Članarina · stanje: istekla, nova uplata od"),
    "clanarina.status.restart_now": Slot("dana uplate.", CAP, "Članarina · stanje: istekla, nova uplata od dana uplate"),
    "clanarina.status.cancelling": Slot("Pretplata je otkazana i vrijedi do", CAP,
                                        "Članarina · stanje: otkazana pretplata, prije datuma"),
    "clanarina.status.renews": Slot("Pretplata se obnavlja automatski", CAP,
                                    "Članarina · stanje: pretplata karticom, prije datuma"),
    "clanarina.status.by_card": Slot("karticom.", CAP, "Članarina · stanje: pretplata karticom, iza datuma"),
    "clanarina.status.overdue": Slot("Uplata je dospjela", CAP, "Članarina · stanje: dospjela uplata, prije datuma"),
    "clanarina.status.grace": Slot("Još možeš rezervirati i trenirati do", CAP,
                                   "Članarina · stanje: dospjela uplata, do kad još može rezervirati i trenirati"),
    "clanarina.status.pay_gym": Slot("Uplati na račun.", CAP,
                                     "Članarina · stanje: dospjela uplata, gdje se plaća"),
    "clanarina.status.valid": Slot("Članarina vrijedi do", CAP, "Članarina · stanje: aktivna, prije datuma kraja razdoblja"),
    # a plan whose payment day staff set after Kraj, between the two: its
    # paid period over, nothing due yet
    "clanarina.status.was": Slot("Članarina je vrijedila do", CAP,
                                 "Članarina · stanje: aktivna, razdoblje završilo prije dana uplate, prije datuma"),
    "clanarina.status.next": Slot("Sljedeću uplatu obavi najkasnije do", CAP,
                                  "Članarina · stanje: aktivna, sljedeća uplata najkasnije do (datum dospijeća)"),
    "clanarina.status.where": Slot("— na račun.", CAP, "Članarina · stanje: aktivna, gdje se plaća"),
    "clanarina.status.slots": Slot("Neiskorišteni termini istječu na taj datum. Otkazan na vrijeme, termin ti se vraća.", CAP,
                                   "Članarina · stanje: ima kupljenih termina"),
    "clanarina.status.spent": Slot("Nemaš više termina za rezervaciju.", CAP,
                                   "Članarina · stanje: kupljeni termini iskorišteni"),
    "clanarina.status.slots_ended": Slot("Neiskorišteni termini istekli su", CAP,
                                         "Članarina · stanje: kupljeni termini istekli, prije datuma"),
    "clanarina.status.slots_ask": Slot("Dokupi nove ili se javi treneru.", CAP,
                                       "Članarina · stanje: kupljeni termini istekli, nakon datuma"),
    "clanarina.portal": Slot("Kartica, računi, otkazivanje", CAP, "Članarina · plan: gumb Stripe portala", required=True),
    "clanarina.switch.kicker": Slot("Promijeni paket", CAP, "Članarina · plan: mala oznaka promjene paketa"),
    "clanarina.switch.cta": Slot("Promijeni", CAP, "Članarina · promjena paketa: gumb potvrde", required=True),
    "clanarina.to_card.hint": Slot("Prebaci na karticu — obnavlja se automatski od sljedeće uplate:", CAP,
                                   "Članarina · plan: uz prelazak na karticu"),
    "clanarina.to_card.go": Slot("Prebaci na karticu", CAP, "Članarina · plan: gumb Prebaci na karticu", required=True),
    "clanarina.subscribe": Slot("Pretplati se karticom", CAP, "Članarina: gumb Pretplati se karticom", required=True),
    "clanarina.lapsed.hint": Slot("Mjesečno, otkazivo bilo kad.", CAP,
                                  "Članarina · plan: ispod gumba istekle članarine"),
    "clanarina.addon.gym": Slot("uz dvoranu", CAP, "Članarina · prehrana: iza iznosa uz dvoranu"),
    "clanarina.addon.online": Slot("uz online", CAP, "Članarina · prehrana: iza iznosa uz online"),
    "clanarina.bills.portal": Slot("Računi i kartica u Stripe portalu", CAP, "Članarina · računi: gumb Stripe portala",
                                   required=True),
    "clanarina.bills.col_date": Slot("Datum", CAP, "Članarina · računi: stupac Datum", required=True),
    "clanarina.bills.col_plan": Slot("Plan", CAP, "Članarina · računi: stupac Plan", required=True),
    "clanarina.bills.col_amount": Slot("Iznos", CAP, "Članarina · računi: stupac Iznos", required=True),
    # a plan paid to the account (30.11.2026): its window's button, beside
    # the plans held by termini or by the group's paket
    "clanarina.pay.slots": Slot("Dokupi termine →", CAP, "Članarina · plan: gumb Dokupi termine", required=True),
    "clanarina.pay.month": Slot("Podaci za uplatu →", CAP, "Članarina · plan: gumb Podaci za uplatu", required=True),
    # ---- the payment window (_uplata.html, 30.11.2026): /uplata/<plan> and
    # the dialog on the landing and /moja-clanarina. Not slots: a plan's
    # name, the amounts and how they add up ("5 × 40 €"), the account's own
    # words, a paket's number, an aria-label ----
    "uplata.kicker": Slot("Uplata na račun", CAP, "Uplata: mala oznaka"),
    "uplata.slots": Slot("Broj termina", CAP, "Uplata: polje Broj termina", required=True),
    "uplata.paket": Slot("Treninga mjesečno", CAP, "Uplata: odabir paketa", required=True),
    "uplata.recount": Slot("Izračunaj", CAP, "Uplata: gumb Izračunaj (bez JavaScripta)", required=True),
    "uplata.total": Slot("Ukupno", CAP, "Uplata: Ukupno, uz iznos", required=True),
    "uplata.per": Slot("/ termin", CAP, "Uplata: uz baznu cijenu jednog termina"),
    "uplata.recipient": Slot("Primatelj", CAP, "Uplata: Primatelj", required=True),
    "uplata.iban": Slot("IBAN", CAP, "Uplata: IBAN", required=True),
    "uplata.amount": Slot("Iznos", CAP, "Uplata: Iznos", required=True),
    "uplata.reference": Slot("Model i poziv na broj", CAP, "Uplata: Model i poziv na broj", required=True),
    "uplata.description": Slot("Opis plaćanja", CAP, "Uplata: Opis plaćanja", required=True),
    "uplata.copy": Slot("Kopiraj", CAP, "Uplata: gumb Kopiraj", required=True),
    "uplata.copied": Slot("Kopirano", CAP, "Uplata: gumb Kopiraj nakon kopiranja", required=True),
    "uplata.code.title": Slot("Skeniraj i plati", CAP, "Uplata · kod: naslov", required=True),
    "uplata.code.text": Slot("Skeniraj kod u aplikaciji svoje banke (slikaj i plati).", CAP, "Uplata · kod: tekst"),
    "uplata.code.phone": Slot("Na ovom mobitelu spremi sliku koda i otvori je u aplikaciji banke ako ona to može, "
                              "ili kopiraj podatke.", CAP, "Uplata · kod: tekst na mobitelu"),
    "uplata.code.save": Slot("Spremi sliku koda", CAP, "Uplata · kod: gumb Spremi sliku", required=True),
    "uplata.after_slots": Slot("Kad uplata stigne, trener ti upiše termine. Od tog dana vrijede mjesec dana.", CAP,
                               "Uplata: što slijedi, za termine"),
    "uplata.after_month": Slot("Kad uplata stigne, trener ti aktivira članarinu.", CAP,
                               "Uplata: što slijedi, za članarinu"),
    "uplata.missing": Slot("Za uplatu se javi treneru.", CAP, "Uplata: dok podaci za uplatu nisu upisani",
                           required=True),
    "uplata.contact": Slot("Pitanja? Javi se treneru:", CAP, "Uplata: ispred kontakta", required=True),
    # ---- an online tier's confirmation (_pretplata.html, 30.11.2026):
    # /pretplata/<tier> and the window. The tier's name and price are the
    # landing's slots; its dates are code. The second box's sentence is a
    # neutral draft for a lawyer to check: what he agrees to is said by the
    # two texts below, the owner's own ----
    "pretplata.title": Slot("Potvrdi pretplatu", CAP, "Pretplata: naslov", required=True),
    "pretplata.lead": Slot("Provjeri sve prije plaćanja.", CAP, "Pretplata: uvodna rečenica"),
    "pretplata.now": Slot("Trenutno", CAP, "Pretplata: Trenutno", required=True),
    "pretplata.none": Slot("Bez online plana", CAP, "Pretplata: kad nema online plana", required=True),
    "pretplata.new": Slot("Novi plan", CAP, "Pretplata: Novi plan", required=True),
    "pretplata.start": Slot("Početak", CAP, "Pretplata: Početak, uz datum", required=True),
    "pretplata.end": Slot("Kraj razdoblja", CAP, "Pretplata: Kraj razdoblja, uz datum", required=True),
    "pretplata.renews_month": Slot("Počinje kad plaćanje uspije i obnavlja se svaki mjesec dok je ne otkažeš.", CAP,
                                   "Pretplata: obnavljanje, mjesečna"),
    "pretplata.renews_year": Slot("Počinje kad plaćanje uspije i obnavlja se svake godine dok je ne otkažeš.", CAP,
                                  "Pretplata: obnavljanje, godišnja"),
    "pretplata.terms_a": Slot("Prihvaćam", CAP, "Pretplata: prva kvačica, početak", required=True),
    "pretplata.terms_contract": Slot("ugovor o pretplati", CAP, "Pretplata: prva kvačica, poveznica na ugovor",
                                     required=True),
    "pretplata.terms_and": Slot("i", CAP, "Pretplata: prva kvačica, između poveznica", required=True),
    "pretplata.terms_use": Slot("uvjete korištenja", CAP, "Pretplata: prva kvačica, poveznica na uvjete",
                                required=True),
    "pretplata.start_now": Slot("Želim da usluga počne odmah i znam kako to utječe na moje pravo na odustanak od "
                                "ugovora.", CAP, "Pretplata: druga kvačica (provjeriti s pravnikom)", required=True),
    "pretplata.cancel": Slot("Odustani", CAP, "Pretplata: gumb Odustani", required=True),
    "pretplata.go": Slot("Nastavi na plaćanje", CAP, "Pretplata: gumb Nastavi na plaćanje", required=True),
    "pretplata.soon": Slot("Online plaćanje stiže uskoro. Dotad se javi treneru.", CAP,
                           "Pretplata: dok online plaćanje nije uključeno", required=True),
    "pretplata.ask": Slot("Cijenu ovog plana dogovori s trenerom.", CAP, "Pretplata: plan bez cijene", required=True),
    "pretplata.same": Slot("Ovo je već tvoj plan.", CAP, "Pretplata: plan koji član već ima", required=True),
    # ---- the legal texts (pravno.html, 30.11.2026; "Tekst je u pripremi."
    # until 6.12.2026, PRAVNO_* above), each far longer than any other; the
    # privacy notice since 6.12.2026 ----
    "pravno.uvjeti.title": Slot("Uvjeti korištenja", CAP, "Uvjeti korištenja: naslov", required=True),
    "pravno.uvjeti.text": Slot(PRAVNO_UVJETI, CAP_LEGAL, "Uvjeti korištenja: tekst", required=True),
    "pravno.ugovor.title": Slot("Ugovor o pretplati", CAP, "Ugovor o pretplati: naslov", required=True),
    "pravno.ugovor.text": Slot(PRAVNO_UGOVOR, CAP_LEGAL, "Ugovor o pretplati: tekst", required=True),
    "pravno.privatnost.title": Slot("Zaštita osobnih podataka", CAP, "Zaštita osobnih podataka: naslov", required=True),
    "pravno.privatnost.text": Slot(PRAVNO_PRIVATNOST, CAP_LEGAL, "Zaštita osobnih podataka: tekst", required=True),
    # The plans' names on /moja-clanarina and nowhere else: the headings of
    # its cards, a plan held and a plan to add. Their defaults are
    # PLAN_LABELS, which stay fixed everywhere else, this page's ledger
    # included: the timetable's rows, /clanarine, the emails and the alerts
    # name the app's own records, and those do not change with the copy.
    **{f"plan.{plan}.name": Slot(label, CAP, f"Članarina: naziv plana · {_plan_word(plan)}")
       for plan, label in PLAN_NAMES.items()},
    # ---- prehrana ----
    # since 25.11.2026 every text of the page: the kicker, the two
    # paragraphs (each split at its bold words, which keep their weight:
    # the words before, the bold ones, the words after) and the button
    "prehrana.kicker": Slot("Prehrana", CAP, "Prehrana: mala oznaka iznad naslova"),
    "prehrana.h1": Slot("Prehrana ide uz trening", CAP, "Prehrana: naslov"),
    "prehrana.text_a": Slot("Za praćenje prehrane koristimo", CAP, "Prehrana · tekst: prije naziva aplikacije"),
    "prehrana.text_app": Slot("MojiMakrosi", CAP, "Prehrana · tekst: naziv aplikacije (podebljano)"),
    "prehrana.text_b": Slot("— aplikaciju u koju opišeš što si jeo svojim riječima, a ona izračuna kalorije i "
                            "makronutrijente te ih usporedi s tvojim ciljevima.", CAP,
                            "Prehrana · tekst: iza naziva aplikacije"),
    "prehrana.hint_a": Slot("Račun na MojiMakrosima je za sada", CAP, "Prehrana · račun: prije podebljane riječi"),
    "prehrana.hint_bold": Slot("odvojen", CAP, "Prehrana · račun: podebljana riječ"),
    "prehrana.hint_b": Slot("od QMT računa — registriraj se istom email adresom, da ih kasnije možemo povezati u "
                            "jedan.", CAP, "Prehrana · račun: iza podebljane riječi"),
    "prehrana.open": Slot("Otvori MojiMakrose ↗", CAP, "Prehrana: gumb Otvori MojiMakrose", required=True),
    "prehrana.note": Slot("Pristup je na poziv — javi se treneru ako se ne možeš registrirati.", CAP, "Prehrana: napomena"),
    # ---- upitnik (26.10.2026): its words around the questions (the
    # questions are rows since 26.10.2026: UPITNIK_* below) ----
    # ---- the chat with the trainer (3.12.2026): the bubble's window and
    # /poruke, one shape (_chat_panel.html); the trainer's inbox is staff's
    # own words ----
    "poruke.title": Slot("Poruke treneru", CAP, "Poruke: naslov (prozor i stranica)", required=True),
    "poruke.lead": Slot("Pitaj trenera što te zanima — jedna poruka dnevno, a odgovor stiže ovdje.", CAP,
                        "Poruke: uvodna rečenica"),
    "poruke.empty": Slot("Još nema poruka.", CAP, "Poruke: prije prve poruke"),
    "poruke.placeholder": Slot("Napiši poruku…", CAP, "Poruke: primjer u polju za poruku"),
    "poruke.send": Slot("Pošalji", CAP, "Poruke: gumb Pošalji", required=True),
    "poruke.limit": Slot("Danas si već poslao/la poruku. Sljedeću možeš poslati sutra.", CAP,
                         "Poruke: poslana današnja poruka", required=True),
    "poruke.me": Slot("Ti", CAP, "Poruke: uz članovu poruku", required=True),
    "poruke.trainer": Slot("Trener", CAP, "Poruke: uz trenerov odgovor", required=True),
    "poruke.read": Slot("Pročitano", CAP, "Poruke: trener je pročitao", required=True),
    # 5.12.2026: the member's edit of today's message until the trainer
    # reads it, the automatic reply outside the chat's working hours (the
    # owner's words, the trainer's voice: "vi"; an emptied text sends
    # none), and a message the trainer sent to many
    "poruke.edit": Slot("Uredi poruku", CAP, "Poruke: gumb Uredi poruku", required=True),
    "poruke.save": Slot("Spremi", CAP, "Poruke: gumb Spremi (uređena poruka)", required=True),
    "poruke.edited": Slot("uređeno", CAP, "Poruke: uz uređenu poruku", required=True),
    "poruke.away": Slot("Čestitamo, otključali ste nagradu: 10 čučnjeva jer ste poslali poruku van radnog vremena.\n"
                        "Javimo se u najkraćem mogućem roku.", CAP,
                        "Poruke: automatski odgovor izvan radnog vremena"),
    "poruke.auto": Slot("automatska poruka", CAP, "Poruke: uz automatski odgovor", required=True),
    "poruke.broadcast": Slot("obavijest", CAP, "Poruke: uz obavijest poslanu više članova", required=True),
    # the step before the questionnaire for one never asked "Spol"
    # (3.12.2026, upitnik_spol.html): its answers are SEXES', the third
    # profil.form.sex_none
    "upitnik.spol.title": Slot("Prije upitnika", CAP, "Upitnik · spol: naslov", required=True),
    "upitnik.spol.lead": Slot("Odaberi spol — tako ti ne postavljamo pitanja koja se tebe ne tiču. "
                              "Možeš ga promijeniti na profilu.", CAP, "Upitnik · spol: uvodna rečenica"),
    "upitnik.title": Slot("Q Move upitnik", CAP, "Upitnik: naslov"),
    "upitnik.intro": Slot("Odgovori su potrebni da bismo ti odredili razinu treninga. Traje oko 2 minute.", CAP,
                          "Upitnik: uvod"),
    **{f"upitnik.part{n}.h": Slot(text, CAP, f"Upitnik: naslov dijela {n}")
       for n, text in enumerate(UPITNIK_PARTS, start=1)},
    "upitnik.yes": Slot("Da", CAP, "Upitnik: odgovor Da"),
    "upitnik.no": Slot("Ne", CAP, "Upitnik: odgovor Ne"),
    "upitnik.consent": Slot("Pristajem na obradu podataka o zdravlju radi izrade programa treninga.", CAP,
                            "Upitnik: privola"),
    # under the consent (6.12.2026): where it is said how they are kept
    "upitnik.privacy_a": Slot("Kako čuvamo podatke o zdravlju, piše u", CAP, "Upitnik: prije poveznice na zaštitu podataka",
                              required=True),
    "upitnik.privacy_link": Slot("Obavijesti o zaštiti osobnih podataka", CAP, "Upitnik: poveznica na zaštitu podataka",
                                 required=True),
    "upitnik.submit": Slot("Spremi upitnik", CAP, "Upitnik: gumb za spremanje"),
    "upitnik.back": Slot("Nazad", CAP, "Upitnik: gumb Nazad"),
    "upitnik.next": Slot("Dalje", CAP, "Upitnik: gumb Dalje"),
    # in the flash after saving and on the karton, when the pain question
    # (the row whose role is "pain") is 7 or more
    "upitnik.pain_note": Slot("Zbog čestih bolova krećeš od početne razine — javi se treneru prije prvog treninga.",
                              CAP, "Upitnik: poruka uz česte bolove"),
    # ---- the guide through the training (29.10.2026; VODIC_SECTIONS above):
    # /upitnik's first screen and /vodic. Its title, each section's four
    # slots, its button; none required (an emptied one stays empty) ----
    "vodic.title": Slot("Dobrodošao/la u vodič kroz trening", CAP, "Vodič: naslov"),
    **{f"vodic.{n}.{part}": (ListSlot(section[part], CAP_ITEMS, CAP, f"Vodič {n}: {word}") if part == "points"
                             else Slot(section[part], CAP, f"Vodič {n}: {word}"))
       for n, section in enumerate(VODIC_SECTIONS, start=1) for part, word in VODIC_PARTS.items()},
    "vodic.cta": Slot("Idemo na upitnik!", CAP, "Vodič: gumb"),
    # ---- the karton (/karton, /karton/<id>; 25.11.2026, the owner: "In the
    # moji karton tab, lets allow the admin to change all of the text, like in
    # other tabs as well"): every static text karton.html prints, in the
    # page's order, area by area (KARTON_AREAS below: the panel "Svi tekstovi
    # kartona" lists them so). A control's words are required (a heading, a
    # button, a link, a label, a <summary>, a table header, a confirm's three
    # texts): emptied, the default comes back; a lead, a hint, a kicker, a
    # chip and an empty line are not, and an emptied one prints nothing. The
    # words before a link carry the dash that leads to it ("Visina nije
    # upisana —"); the period after the link is the template's. The trainer's
    # view of a client and a staff member's own karton have their own
    # variants (karton.staff.*). Not slots: the sentences built around a
    # value (the head line, "Razina 2 od 3 — …", "napor 7/10", "3 vježbe", a
    # date, a name, a count, a confirm that names a value, the photo field's
    # label with its size in MB), the tables' cells, LEVELS, FEELING_LABELS,
    # the months, the upitnik's own questions and answers, the routes'
    # flashes, every aria-label and alt, the crumbs and the nav ----
    "karton.head.title": Slot("Moj karton", CAP, "Karton: naslov", required=True),
    # (.lead, "Dnevnik treninga, upitnik i termini na jednom mjestu.", left
    # the registry 6.12.2026 with the photos' empty hint and the diary's
    # three leads, the owner: "Lets remove useless text like "Dnevnik
    # treninga, upitnik i termini na jednom mjestu." in the Karton": a
    # sentence that only names what the card under it already shows)
    "karton.upitnik.eyebrow": Slot("Upitnik", CAP, "Karton · upitnik: mala oznaka"),
    "karton.upitnik.redo": Slot("Ispuni ponovno", CAP, "Karton · upitnik: gumb Ispuni ponovno", required=True),
    "karton.upitnik.old": Slot("Stari upitnik —", CAP, "Karton · upitnik: stari upitnik, prije poveznice"),
    "karton.upitnik.old_link": Slot("ispuni novi", CAP, "Karton · upitnik: poveznica na novi upitnik", required=True),
    "karton.upitnik.none_title": Slot("Upitnik još nije ispunjen", CAP, "Karton · upitnik: naslov dok nije ispunjen",
                                      required=True),
    "karton.upitnik.none_text": Slot("Prema odgovorima te svrstavamo u razinu — programi se otvaraju odmah.", CAP,
                                     "Karton · upitnik: tekst dok nije ispunjen"),
    "karton.upitnik.none_gym": Slot("Pomaže treneru da ti prilagodi trening.", CAP,
                                    "Karton · upitnik: tekst dok nije ispunjen, samo dvorana"),
    "karton.upitnik.fill": Slot("Ispuni upitnik", CAP, "Karton · upitnik: gumb Ispuni upitnik", required=True),
    "karton.upitnik.no_plan": Slot("Upitnik možeš ispuniti kad imaš članarinu za dvoranu ili online treninge.", CAP,
                                   "Karton · upitnik: bez članarine"),
    "karton.limits.title": Slot("Ograničenja i bolovi", CAP, "Karton · ograničenja: naslov", required=True),
    "karton.limits.edit": Slot("Uredi", CAP, "Karton · ograničenja: gumb Uredi", required=True),
    "karton.limits.empty": Slot("Nema upisanih ograničenja.", CAP, "Karton · ograničenja: kad nema teksta"),
    "karton.limits.placeholder": Slot("npr. bol u koljenu pri čučnju, stara ozljeda ramena", CAP,
                                      "Karton · ograničenja: primjer u praznom polju"),
    "karton.limits.save": Slot("Spremi", CAP, "Karton · ograničenja: gumb Spremi", required=True),
    "karton.limits.cancel": Slot("Odustani", CAP, "Karton · ograničenja: gumb Odustani", required=True),
    # the documents under the limitations (25.11.2026, Amir: "U ograničenja i
    # bolovi treba dodati mogućnost da se doda slika ili pdf"): the member's
    # button beside Uredi, the list's caption, the form's name field and its
    # buttons (the file field's label says its size in MB: code), each
    # document's chip
    "karton.limits.add_doc": Slot("Dodaj dokument", CAP, "Karton · ograničenja: gumb Dodaj dokument", required=True),
    "karton.limits.docs": Slot("Dokumenti", CAP, "Karton · ograničenja: naslov popisa dokumenata", required=True),
    "karton.limits.doc_name": Slot("Naziv (neobavezno)", CAP, "Karton · ograničenja: polje Naziv dokumenta",
                                   required=True),
    "karton.limits.doc_save": Slot("Spremi", CAP, "Karton · ograničenja: gumb Spremi dokument", required=True),
    "karton.limits.doc_cancel": Slot("Odustani", CAP, "Karton · ograničenja: gumb Odustani od dokumenta",
                                     required=True),
    "karton.limits.chip_pdf": Slot("PDF", CAP, "Karton · ograničenja: oznaka PDF"),
    "karton.limits.chip_image": Slot("slika", CAP, "Karton · ograničenja: oznaka slike"),
    # in place of the upload controls for a member who never had a plan
    # (6.12.2026, the owner: "1) yes", db.may_upload): one line, in this card
    # where the documents would be and in the photos card under its own
    "karton.limits.no_plan": Slot("Dokumente i fotografije možeš dodavati kad imaš članarinu.", CAP,
                                  "Karton · ograničenja i fotografije: bez članarine nema dodavanja"),
    # "Tjelesna kompozicija" since 25.11.2026 (Amir: "Tjelesna masa tu bi
    # promijenio u tjelesna kompozicija gdje opet mogu dodati pdf ili sliku ili
    # samo upisati ručno masu"; "Tjelesna masa" until then): its entries a
    # mass, a document, or both
    "karton.weight.title": Slot("Tjelesna kompozicija", CAP, "Karton · masa: naslov", required=True),
    "karton.weight.add": Slot("Upiši", CAP, "Karton · masa: gumb Upiši", required=True),
    # the height, here since 26.11.2026 (the owner's note: "visinu maknut iz
    # profila u karton"; /profil's field until then, whose link "uredi" /
    # "upiši je na profilu" led there: karton.weight.height_edit, .no_height
    # and .no_height_link left the registry, new keys for new words, so an
    # edit of the old ones never prints in a new place). Since 6.12.2026 a
    # field of the card's one form (the owner: "height should be input on
    # the press of the same button as weight"): its own toggle and buttons,
    # .height_change / .height_add / .height_save / .height_cancel, left the
    # registry. The card shows the two numbers alike under their labels
    # (the owner: "why is the height number so small"), the head's rows
    # print the same labels; a number not yet known says .height_none /
    # .empty under its label.
    "karton.weight.height_label": Slot("Visina", CAP, "Karton · masa: oznaka Visina", required=True),
    "karton.weight.mass_label": Slot("Masa", CAP, "Karton · masa: oznaka Masa", required=True),
    "karton.weight.height_none": Slot("Još nije upisana.", CAP, "Karton · masa: bez visine"),
    "karton.weight.height_field": Slot("Visina (cm)", CAP, "Karton · masa: polje Visina", required=True),
    "karton.weight.empty": Slot("Još nije upisana.", CAP, "Karton · masa: kad nema unosa"),
    "karton.weight.kg": Slot("Kilogrami", CAP, "Karton · masa: polje Kilogrami", required=True),
    "karton.weight.day": Slot("Datum", CAP, "Karton · masa: polje Datum", required=True),
    "karton.weight.hint": Slot("Upiši masu, dodaj dokument (npr. ispis analize sastava tijela) ili oboje.", CAP,
                               "Karton · masa: savjet u obrascu"),
    "karton.weight.save": Slot("Spremi", CAP, "Karton · masa: gumb Spremi", required=True),
    "karton.weight.cancel": Slot("Odustani", CAP, "Karton · masa: gumb Odustani", required=True),
    "karton.weight.more": Slot("prikaži sve", CAP, "Karton · masa: starije unose prikaži sve", required=True),
    "karton.photos.title": Slot("Napredak — fotografije", CAP, "Karton · fotografije: naslov", required=True),
    "karton.photos.add": Slot("Dodaj fotografiju", CAP, "Karton · fotografije: gumb Dodaj", required=True),
    "karton.photos.replace": Slot("Zamijeni ovomjesečnu", CAP, "Karton · fotografije: gumb Zamijeni", required=True),
    "karton.photos.month": Slot("Mjesec", CAP, "Karton · fotografije: polje Mjesec", required=True),
    "karton.photos.rule": Slot("Jedna fotografija po mjesecu: nova za isti mjesec zamjenjuje staru.", CAP,
                               "Karton · fotografije: pravilo ispod polja"),
    "karton.photos.save": Slot("Spremi", CAP, "Karton · fotografije: gumb Spremi", required=True),
    "karton.photos.cancel": Slot("Odustani", CAP, "Karton · fotografije: gumb Odustani", required=True),
    "karton.photos.empty": Slot("Još nema fotografija.", CAP, "Karton · fotografije: kad nema fotografija"),
    # (.hint, the empty card's "Jedna fotografija mjesečno, kad želiš — za
    # usporedbu kroz vrijeme.", left the registry 6.12.2026: the form's
    # rule says it where it matters, see karton.head)
    "karton.maxes.title": Slot("Procijenjeni maksimumi", CAP, "Karton · maksimumi: naslov", required=True),
    # (.hint, the formula's sentence, left the registry 6.12.2026, the
    # owner: "Lets also remove this text and just put "jos nema upisanih
    # vjezbi"", the empty line's words since)
    "karton.maxes.col_exercise": Slot("Vježba", CAP, "Karton · maksimumi: stupac Vježba", required=True),
    "karton.maxes.col_value": Slot("Procjena", CAP, "Karton · maksimumi: stupac Procjena", required=True),
    "karton.maxes.col_from": Slot("Iz", CAP, "Karton · maksimumi: stupac Iz", required=True),
    "karton.maxes.empty": Slot("Još nema upisanih vježbi.", CAP,
                               "Karton · maksimumi: kad nema serija"),
    # "Povijest vježbe" (25.11.2026, the owner: "We need a search bar for each
    # user. Admins can access everyone's karton and search a particular
    # exercise."): the card's heading, the picker's label and its button, the
    # fold of the older times, the two empty states ("Zadnji put: …",
    # "Procjena maksimuma: …" are built around a value: code)
    "karton.history.title": Slot("Povijest vježbe", CAP, "Karton · povijest vježbe: naslov", required=True),
    "karton.history.exercise": Slot("Vježba", CAP, "Karton · povijest vježbe: polje Vježba", required=True),
    "karton.history.show": Slot("Prikaži", CAP, "Karton · povijest vježbe: gumb Prikaži", required=True),
    "karton.history.more": Slot("prikaži sve", CAP, "Karton · povijest vježbe: starije prikaži sve", required=True),
    "karton.history.empty": Slot("Još nema upisanih vježbi.", CAP, "Karton · povijest vježbe: kad nema vježbi"),
    "karton.history.unknown": Slot("Ta vježba nije u ovom kartonu.", CAP,
                                   "Karton · povijest vježbe: vježba nije u kartonu"),
    "karton.termini.title": Slot("Nadolazeći termini", CAP, "Karton · termini: naslov", required=True),
    "karton.termini.canceled": Slot("OTKAZANO", CAP, "Karton · termini: oznaka otkazanog termina"),
    "karton.termini.empty": Slot("Nema rezervacija.", CAP, "Karton · termini: kad nema rezervacija"),
    "karton.termini.open": Slot("Otvori raspored →", CAP, "Karton · termini: poveznica na raspored", required=True),
    # a termin's gym training (26.11.2026, build 3): its way in while it is
    # open, the raspored's "Tvoj sljedeći termin"'s since 27.11.2026 alone
    # (build 2 of the dvoranski treninzi: the karton's termini, and the hint
    # under them when a training opens, karton.termini.gym_before / _after,
    # gave way to the tab's "Otvoreni treninzi")
    "karton.termini.gym_link": Slot("Upiši trening →", CAP, "Karton · termini: poveznica Upiši trening (na rasporedu)",
                                    required=True),
    "karton.diary.title": Slot("Dnevnik treninga", CAP, "Karton · dnevnik: naslov", required=True),
    # (.lead, "Svaki odrađeni termin završi ovdje — …", left the registry
    # 6.12.2026 with the trainer's view's and a staff member's own: each row
    # carries its own "Upiši trening" and "Nisam bio/la"; see karton.head)
    "karton.diary.online": Slot("Online trening", CAP, "Karton · dnevnik: oznaka online treninga"),
    # a training outside a termin is called just "Trening" everywhere since
    # 30.11.2026 ("Trening izvan termina" until then; the owner's rename)
    "karton.diary.outside": Slot("Trening", CAP, "Karton · dnevnik: oznaka treninga bez termina"),
    "karton.diary.edit": Slot("Uredi", CAP, "Karton · dnevnik: gumb Uredi", required=True),
    "karton.diary.delete": Slot("Obriši", CAP, "Karton · dnevnik: gumb Obriši", required=True),
    "karton.diary.absent_chip": Slot("Nisam bio/la", CAP, "Karton · dnevnik: oznaka izostanka"),
    "karton.diary.undo": Slot("Poništi", CAP, "Karton · dnevnik: gumb Poništi", required=True),
    "karton.diary.canceled": Slot("Otkazano", CAP, "Karton · dnevnik: oznaka otkazanog termina"),
    # a termin's row with no gym training yet (26.11.2026, build 3: "Ispuni
    # osvrt" went with its form), inside its window and after it, and a
    # training's way in from its row
    "karton.diary.gym_none_open": Slot("Trening još nije upisan.", CAP, "Karton · dnevnik: trening još nije upisan"),
    "karton.diary.gym_fill": Slot("Upiši trening", CAP, "Karton · dnevnik: gumb Upiši trening", required=True),
    "karton.diary.gym_none": Slot("Trening nije upisan.", CAP, "Karton · dnevnik: trening nije upisan"),
    "karton.diary.gym_open": Slot("Otvori trening", CAP, "Karton · dnevnik: gumb Otvori trening", required=True),
    "karton.diary.absent": Slot("Nisam bio/la", CAP, "Karton · dnevnik: gumb Nisam bio/la", required=True),
    "karton.diary.sets": Slot("Serije", CAP, "Karton · dnevnik: Serije", required=True),
    "karton.diary.empty": Slot("Još nema odrađenih termina —", CAP, "Karton · dnevnik: prazan dnevnik, prije poveznice"),
    "karton.diary.empty_link": Slot("rezerviraj prvi", CAP, "Karton · dnevnik: poveznica na raspored", required=True),
    # the diary's month calendar (5.12.2026): its legend's four marks, the
    # way back from a day to its month, the line of a month without any
    "karton.diary.cal_done": Slot("trening upisan", CAP, "Karton · dnevnik, kalendar: upisan trening"),
    "karton.diary.cal_todo": Slot("čeka upis", CAP, "Karton · dnevnik, kalendar: trening čeka upis"),
    "karton.diary.cal_absent": Slot("nisam bio/la", CAP, "Karton · dnevnik, kalendar: izostanak"),
    "karton.diary.cal_next": Slot("rezerviran termin", CAP, "Karton · dnevnik, kalendar: termin koji dolazi"),
    "karton.diary.cal_all": Slot("Cijeli mjesec", CAP, "Karton · dnevnik, kalendar: gumb Cijeli mjesec", required=True),
    "karton.diary.cal_none": Slot("U ovom mjesecu nema upisa.", CAP, "Karton · dnevnik, kalendar: mjesec bez upisa"),
    # an old training outside a termin's date (a TrainingLog row's edit
    # form); the form that made a new one ("+ Dodaj trening izvan termina",
    # its heading, "Dodaj trening", "Odustani") went to the tab on
    # 27.11.2026 (build 2 of the dvoranski treninzi: gym.tab.*)
    "karton.outside.day": Slot("Datum", CAP, "Karton · trening bez termina: polje Datum", required=True),
    "karton.osvrt.effort": Slot("Napor (1 lagano – 10 maksimalno)", CAP, "Karton · osvrt: polje Napor", required=True),
    "karton.osvrt.feeling": Slot("Osjećaj", CAP, "Karton · osvrt: polje Osjećaj", required=True),
    "karton.osvrt.note_edit": Slot("Komentar", CAP, "Karton · osvrt: polje Komentar pri uređivanju", required=True),
    "karton.osvrt.edit_save": Slot("Spremi", CAP, "Karton · osvrt: gumb Spremi pri uređivanju", required=True),
    "karton.osvrt.edit_cancel": Slot("Odustani", CAP, "Karton · osvrt: gumb Odustani pri uređivanju", required=True),
    "karton.confirm.weight_title": Slot("Obrisati unos?", CAP, "Karton · brisanje mase: naslov", required=True),
    "karton.confirm.weight_cta": Slot("Obriši unos", CAP, "Karton · brisanje mase: gumb", required=True),
    "karton.confirm.photo_title": Slot("Obrisati fotografiju?", CAP, "Karton · brisanje fotografije: naslov",
                                       required=True),
    "karton.confirm.photo_cta": Slot("Obriši fotografiju", CAP, "Karton · brisanje fotografije: gumb", required=True),
    "karton.confirm.doc_title": Slot("Obrisati dokument?", CAP, "Karton · brisanje dokumenta: naslov", required=True),
    "karton.confirm.doc_cta": Slot("Obriši dokument", CAP, "Karton · brisanje dokumenta: gumb", required=True),
    "karton.confirm.osvrt_title": Slot("Obrisati osvrt?", CAP, "Karton · brisanje osvrta: naslov", required=True),
    "karton.confirm.osvrt_text": Slot("Napor, osjećaj, komentar i vježbe bit će trajno obrisani. Termin ostaje u "
                                      "dnevniku i osvrt možeš ispuniti ponovno.", CAP,
                                      "Karton · brisanje osvrta: tekst", required=True),
    "karton.confirm.osvrt_cta": Slot("Obriši osvrt", CAP, "Karton · brisanje osvrta: gumb", required=True),
    "karton.confirm.outside_title": Slot("Obrisati trening?", CAP, "Karton · brisanje treninga: naslov", required=True),
    "karton.confirm.outside_text": Slot("Trening će biti trajno obrisan: datum, napor, osjećaj, "
                                        "komentar i vježbe.", CAP, "Karton · brisanje treninga: tekst", required=True),
    "karton.confirm.outside_cta": Slot("Obriši trening", CAP, "Karton · brisanje treninga: gumb", required=True),
    "karton.confirm.absent_title": Slot("Nisi bio/la na terminu?", CAP, "Karton · izostanak: naslov", required=True),
    "karton.confirm.absent_text": Slot("Termin se miče iz dnevnika kao odrađen trening i ostaje zabilježen kao "
                                       "izostanak. Uvijek ga možeš vratiti klikom na Poništi.", CAP,
                                       "Karton · izostanak: tekst", required=True),
    "karton.confirm.absent_cta": Slot("Da, nisam bio/la", CAP, "Karton · izostanak: gumb", required=True),
    # the variants: a staff member's own karton (24.11.2026) and the
    # trainer's view of a client's (/karton/<id>), where they differ from a
    # member's own
    # (.own_lead, a staff member's own karton's lead, left the registry
    # 6.12.2026, the owner: "Lets also remove the "Tvoj vlastiti karton:
    # dnevnik treninga, maksimumi, masa i fotografije." sentence")
    "karton.staff.review": Slot("Zahtijeva pregled", CAP, "Karton · pogled trenera: oznaka Zahtijeva pregled"),
    "karton.staff.old": Slot("Stari upitnik.", CAP, "Karton · pogled trenera: stari upitnik"),
    "karton.staff.answers": Slot("Odgovori", CAP, "Karton · pogled trenera: Odgovori", required=True),
    "karton.staff.upitnik_none": Slot("Upitnik još nije ispunjen.", CAP,
                                      "Karton · pogled trenera: upitnik nije ispunjen"),
    "karton.staff.limits_flag": Slot("Ograničenja", CAP, "Karton · pogled trenera: oznaka Ograničenja"),
    "karton.staff.weight_history": Slot("Povijest", CAP, "Karton · pogled trenera: Povijest mase", required=True),
    "karton.staff.maxes_empty": Slot("Još nema upisanih vježbi.", CAP, "Karton · pogled trenera: kad nema serija"),
    # (.diary_lead and .own_diary_lead, the diary's leads of the trainer's
    # view and of a staff member's own karton, left the registry 6.12.2026:
    # see karton.diary)
    "karton.staff.diary_empty": Slot("Još nema odrađenih termina.", CAP, "Karton · pogled trenera: prazan dnevnik"),
    "karton.staff.own_diary_empty": Slot("Još nema treninga u dnevniku.", CAP, "Karton · osoblje: prazan dnevnik"),
    # ==== every other page a member or a guest reaches (25.11.2026, the
    # owner to Amir: "svugdje ikad uvest pravilo da može uređivat"; to
    # Fable: "If there is a place where he is not allowed to change text,
    # lets allow it"): every static text the page prints, <page>.<area>.<name>,
    # page by page in the page's order, its default the text the page
    # printed, character for character. A control's words are required, as
    # the karton's (a heading, a button, a link, a label, a <summary>, a
    # table header, a confirm's three texts, and a caption before a value,
    # "Odmor između serija:"); a lead, a hint, a kicker, a chip, a state's
    # word, an empty line and a placeholder are not. Where the same words
    # do the same job in two places of a page (or of the online pages, or
    # of a page and its window), one slot prints in both. What stays code
    # is in the module's docstring. ====
    # ---- the raspored (calendar.html): a client's week, the phone's day
    # view, the month, the sheet, "Tvoj sljedeći termin", the dialogs and the
    # booking gate, and the trainer's variants ----
    "raspored.series.booked": Slot("Rezervirano ✓", CAP, "Raspored · ponavljanje: potvrda Rezervirano ✓"),
    "raspored.series.until": Slot("Isti termin svaki tjedan do", CAP,
                                  "Raspored · ponavljanje: Isti termin svaki tjedan do (gumb i kvačica)", required=True),
    "raspored.report.title": Slot("Nisu rezervirani svi termini", CAP, "Raspored · izvještaj ponavljanja: naslov",
                                  required=True),
    "raspored.report.booked": Slot("Rezervirano:", CAP, "Raspored · izvještaj ponavljanja: Rezervirano:", required=True),
    "raspored.report.nothing": Slot("ništa", CAP, "Raspored · izvještaj ponavljanja: kad nije rezervirano ništa"),
    "raspored.report.skipped": Slot("Nije rezervirano:", CAP, "Raspored · izvještaj ponavljanja: Nije rezervirano:",
                                    required=True),
    # the reasons a date was not booked, after its date ("2.12. — termin je
    # popunjen"), by the redirect's key (app.SKIP_KEYS)
    **{f"raspored.report.why_{key}": Slot(text, CAP, f"Raspored · izvještaj ponavljanja: razlog, {text}", required=True)
       for key, text in (("popunjen", "termin je popunjen"), ("otkazan", "termin je otkazan"),
                         ("rezervirano", "već imaš rezervaciju"), ("zatvoren", "termin je zatvoren"),
                         ("prosao", "termin je već prošao"), ("prozor", "termin je predaleko unaprijed"),
                         ("razdoblje", "članarina tada ne vrijedi"))},
    "raspored.report.spent": Slot("Nemaš više kupljenih termina, ostatak nije rezerviran.", CAP,
                                  "Raspored · izvještaj ponavljanja: kupljeni termini iskorišteni", required=True),
    "raspored.report.ok": Slot("U redu", CAP, "Raspored · izvještaj ponavljanja: gumb U redu (i u prozoru termina)",
                               required=True),
    "raspored.head.title": Slot("Raspored", CAP, "Raspored: naslov", required=True),
    # the week and the month have an arrow on each side of their interval and
    # two icons for the views, no words (30.11.2026: raspored.view.*,
    # raspored.month.prev / .next and, the desktop's three buttons,
    # raspored.week.prev / .today / .next until then)
    # the card that asks a member of the gym for the questionnaire (1.12.2026)
    "raspored.upitnik.title": Slot("Ispuni upitnik prije treninga", CAP, "Raspored · upitnik: naslov", required=True),
    "raspored.upitnik.text": Slot("Trener tako unaprijed zna tvoje ciljeve, ozljede i zdravstveno stanje. Traje "
                                  "nekoliko minuta.", CAP, "Raspored · upitnik: tekst"),
    "raspored.upitnik.fill": Slot("Ispuni upitnik", CAP, "Raspored · upitnik: gumb Ispuni upitnik", required=True),
    "raspored.upitnik.later": Slot("Podsjeti me za mjesec dana", CAP, "Raspored · upitnik: gumb Podsjeti me",
                                   required=True),
    "raspored.next.kicker": Slot("Tvoj sljedeći termin", CAP, "Raspored · sljedeći termin: mala oznaka"),
    "raspored.next.canceled": Slot("OTKAZANO", CAP, "Raspored · sljedeći termin: oznaka otkazanog (i u Moje rezervacije)"),
    "raspored.next.cutoff": Slot("Otkazivanje do", CAP,
                                 "Raspored · sljedeći termin: Otkazivanje do, prije broja sati (i u Moje rezervacije)"),
    # (8.12.2026, the owner: "put the google sync option for people who are
    # eligible for that on the raspored tab") his Google Calendar's card
    # under the next termin (#gkal, app._google_block): its caption, its
    # sentence while he is not connected, the one while Google refuses the
    # connection; its two buttons are the profile's (profil.kalendar.g_connect,
    # .g_again: the same words doing the same job). "Termini u tvom kalendaru
    # →" (raspored.next.calendar, 7.12.2026) went with the calendar's link.
    "raspored.gkal.kicker": Slot("Google kalendar", CAP, "Raspored · Google kalendar: mala oznaka"),
    "raspored.gkal.lead": Slot("Termini odmah u tvom kalendaru.", CAP,
                               "Raspored · Google kalendar: rečenica dok nije povezan"),
    "raspored.gkal.broken": Slot("Veza s Google kalendarom je prekinuta.", CAP,
                                 "Raspored · Google kalendar: veza prekinuta"),
    "raspored.month.legend_covered": Slot("članarina aktivna", CAP, "Raspored · mjesec: legenda, članarina aktivna"),
    "raspored.month.legend_grace": Slot("uplata dospijeva", CAP, "Raspored · mjesec: legenda, uplata dospijeva"),
    "raspored.month.legend_mine": Slot("tvoja rezervacija", CAP, "Raspored · mjesec: legenda, tvoja rezervacija"),
    "raspored.month.legend_today": Slot("danas", CAP, "Raspored · mjesec: legenda, danas"),
    # (5.12.2026) the bar under a day's number: how full its termini are
    "raspored.month.legend_busy": Slot("popunjenost termina", CAP, "Raspored · mjesec: legenda, popunjenost"),
    # the plan's two dates under the month and the week (15.12.2026, the
    # owner: "the 'kraj clanarine' should be the date when the subscription
    # ends, not when the end of grace period ends"): Kraj, "je vrijedila"
    # from its day on, then dospijeće, the last day to pay ("Članarina
    # vrijedi do 22.12.2026. Uplata najkasnije do 29.12.2026."); until then
    # "Članarina vrijedi do" dospijeće alone
    "raspored.plan.until": Slot("Članarina vrijedi do", CAP,
                                "Raspored · članarina: Članarina vrijedi do, prije datuma kraja razdoblja (mjesec i tjedan)"),
    "raspored.plan.was": Slot("Članarina je vrijedila do", CAP,
                              "Raspored · članarina: Članarina je vrijedila do, kad je kraj razdoblja prošao"),
    "raspored.plan.pay": Slot("Uplata najkasnije do", CAP,
                              "Raspored · članarina: Uplata najkasnije do, prije datuma dospijeća"),
    "raspored.month.none": Slot("Nemaš aktivnu članarinu za treninge u dvorani.", CAP, "Raspored · mjesec: bez članarine"),
    # (15.12.2026) a tap on a day shows its termini under the month; with
    # none open (a month without today), this line where they would be
    "raspored.month.pick": Slot("Odaberi dan u kalendaru da vidiš njegove termine.", CAP,
                                "Raspored · mjesec: kad nijedan dan nije odabran"),
    "raspored.gate.link": Slot("Odaberi plan →", CAP, "Raspored · članarina: poveznica Odaberi plan (mjesec i tjedan)",
                               required=True),
    "raspored.week.beyond": Slot("Termini se objavljuju", CAP,
                                 "Raspored · tjedan: Termini se objavljuju, prije broja tjedana"),
    "raspored.week.empty": Slot("Ovaj tjedan nema termina.", CAP, "Raspored · tjedan: tjedan bez termina"),
    "raspored.week.add": Slot("Dodaj ih u rasporedu →", CAP, "Raspored · tjedan: trenerova poveznica na termine",
                              required=True),
    # a termin's state, the card's line and the phone's row alike
    "raspored.state.canceled": Slot("otkazano", CAP, "Raspored · termin: stanje otkazano"),
    "raspored.state.closed": Slot("zatvoreno", CAP, "Raspored · termin: stanje zatvoreno"),
    "raspored.state.mine": Slot("rezervirano ✓", CAP, "Raspored · termin: stanje rezervirano ✓"),
    "raspored.state.free": Slot("slobodno", CAP, "Raspored · termin: stanje slobodno (1:1)"),
    "raspored.state.taken": Slot("zauzeto", CAP, "Raspored · termin: stanje zauzeto (1:1)"),
    "raspored.state.full": Slot("puno", CAP, "Raspored · termin: stanje puno (red na mobitelu)"),
    "raspored.trainer.roster": Slot("Polaznici", CAP, "Raspored · termin: trenerov gumb Polaznici", required=True),
    "raspored.termin.cancel": Slot("Otkaži", CAP, "Raspored · termin: gumb Otkaži", required=True),
    "raspored.termin.need": Slot("potrebna članarina", CAP, "Raspored · termin: potrebna članarina"),
    # a plan held by termini (30.11.2026) with none left: its termini's
    # word; what is left of each such plan, under the week and the month
    # ("Preostali termini: Reformer 3 · Individualni trening 1", code after
    # it), and the way to more
    "raspored.termin.spent": Slot("nema više termina", CAP, "Raspored · termin: kupljeni termini iskorišteni"),
    "raspored.slots.left": Slot("Preostali termini:", CAP, "Raspored · kupljeni termini: prije broja po planu",
                                required=True),
    "raspored.slots.more": Slot("Dokupi termine →", CAP, "Raspored · kupljeni termini: poveznica Dokupi termine",
                                required=True),
    "raspored.termin.book": Slot("Rezerviraj", CAP, "Raspored · termin: gumb Rezerviraj (i u prozoru termina)",
                                 required=True),
    "raspored.day.none": Slot("Nema termina", CAP, "Raspored · dan: dan bez termina"),
    "raspored.gate.none": Slot("Nemaš aktivnu članarinu — bez nje rezervacija nije moguća.", CAP,
                               "Raspored · članarina: bez članarine"),
    "raspored.gate.renew": Slot("— za kasnije termine produlji članarinu.", CAP,
                                "Raspored · članarina: iza datuma, produlji članarinu"),
    "raspored.gate.renew_link": Slot("Moja članarina →", CAP, "Raspored · članarina: poveznica Moja članarina",
                                     required=True),
    "raspored.mine.title": Slot("Moje rezervacije", CAP, "Raspored · moje rezervacije: naslov", required=True),
    # the phone's bottom sheet: its buttons, its note, the lead its script writes
    "raspored.sheet.cancel": Slot("Odustani", CAP, "Raspored · prozor termina: gumb Odustani", required=True),
    "raspored.sheet.late": Slot("Otkazivanje je moguće do", CAP,
                                "Raspored · prozor termina: Otkazivanje je moguće do, prije broja sati"),
    "raspored.sheet.booked": Slot("Rezervirano", CAP, "Raspored · prozor termina: rezervirani termin"),
    "raspored.sheet.free": Slot("Termin je slobodan.", CAP, "Raspored · prozor termina: slobodan termin 1:1"),
    # the confirms (base.html's #confirmDlg); their text names the termin: code
    "raspored.confirm.cancel_title": Slot("Otkazati rezervaciju?", CAP, "Raspored · otkazivanje: naslov potvrde",
                                          required=True),
    "raspored.confirm.cancel_cta": Slot("Otkaži rezervaciju", CAP,
                                        "Raspored · otkazivanje: gumb potvrde (i u prozoru termina)", required=True),
    "raspored.confirm.drop_title": Slot("Maknuti otkazani termin?", CAP, "Raspored · otkazani termin: naslov potvrde",
                                        required=True),
    "raspored.confirm.drop_cta": Slot("Makni", CAP, "Raspored · otkazani termin: gumb potvrde", required=True),
    # ---- the online treninzi: the client's list (treninzi.html; staff's is
    # treninzi_admin.html), a programme (trening_view.html), a day
    # (trening_day.html), staff's variants on these too ----
    "treninzi.head.title": Slot("Moji online treninzi", CAP, "Online treninzi · popis: naslov", required=True),
    "treninzi.head.lead": Slot("Programi tvoje razine — određuje je upitnik.", CAP, "Online treninzi · popis: uvodna rečenica"),
    "treninzi.no_plan.title": Slot("Online treninzi su dio zasebne članarine.", CAP,
                                   "Online treninzi · popis: bez online članarine, prva rečenica"),
    "treninzi.no_plan.text": Slot("Javi se treneru za pristup.", CAP,
                                  "Online treninzi · popis: bez online članarine, druga rečenica"),
    "treninzi.upitnik.title": Slot("Ispuni upitnik za online trening", CAP, "Online treninzi · popis: naslov upitnika",
                                   required=True),
    "treninzi.upitnik.text": Slot("Prema odgovorima te svrstavamo u razinu (početna / srednja / napredna) — programi se "
                                  "otvaraju odmah.", CAP, "Online treninzi · popis: tekst upitnika"),
    "treninzi.upitnik.fill": Slot("Ispuni upitnik", CAP, "Online treninzi · popis: gumb Ispuni upitnik", required=True),
    "treninzi.level.redo": Slot("promijeni (ispuni upitnik ponovno)", CAP, "Online treninzi · popis: poveznica uz razinu",
                                required=True),
    "treninzi.empty.title": Slot("Programi za tvoju razinu još se pripremaju.", CAP,
                                 "Online treninzi · popis: nema programa, prva rečenica"),
    "treninzi.empty.text": Slot("Trener slaže sadržaj — provjeri uskoro.", CAP,
                                "Online treninzi · popis: nema programa, druga rečenica"),
    "program.head.venue": Slot("dvoranski", CAP, "Online treninzi · program: oznaka dvoranski (trener)"),
    "program.edit": Slot("Uredi program", CAP, "Online treninzi · program: gumb Uredi program (trener)", required=True),
    "program.state.open": Slot("u tijeku", CAP, "Online treninzi · program: trening u tijeku"),
    "program.state.stale": Slot("nedovršen", CAP, "Online treninzi · program: nedovršen trening"),
    "program.empty": Slot("Program još nema treninga.", CAP, "Online treninzi · program: bez treninga"),
    "program.empty_staff": Slot("Program još nema treninga — dodaj prvi u uređivanju.", CAP,
                                "Online treninzi · program: bez treninga (trener)"),
    "dan.meta.suggested": Slot("Preporučeno:", CAP, "Online treninzi · trening: Preporučeno: (i na programu)",
                               required=True),
    "dan.meta.circuit": Slot("kružni trening", CAP, "Online treninzi · trening: oznaka kružni trening (i na programu)"),
    "dan.state.new": Slot("Još nije odrađen.", CAP, "Online treninzi · trening: još nije odrađen"),
    "dan.state.open": Slot("U tijeku — nastavi gdje si stao/la.", CAP, "Online treninzi · trening: u tijeku"),
    "dan.go.start": Slot("Kreni", CAP, "Online treninzi · trening: gumb Kreni", required=True),
    "dan.go.resume": Slot("Nastavi", CAP, "Online treninzi · trening: gumb Nastavi", required=True),
    "dan.drop.button": Slot("Odbaci započeti trening", CAP, "Online treninzi · trening: gumb Odbaci započeti trening",
                            required=True),
    # its confirm, the finish screen's "Odbaci trening" asks the same
    "dan.drop.title": Slot("Odbaciti započeti trening?", CAP,
                           "Online treninzi · odbacivanje: naslov potvrde (i na kraju treninga)", required=True),
    "dan.drop.text": Slot("Spremljene serije ovog pokušaja se brišu. Trening možeš započeti ponovno.", CAP,
                          "Online treninzi · odbacivanje: tekst potvrde (i na kraju treninga)", required=True),
    "dan.drop.cta": Slot("Odbaci", CAP, "Online treninzi · odbacivanje: gumb potvrde (i na kraju treninga)", required=True),
    "dan.edit": Slot("Uredi trening", CAP, "Online treninzi · trening: gumb Uredi trening (trener)", required=True),
    "dan.video.hint": Slot("Uvodni video — pogledaj ga prije treninga.", CAP, "Online treninzi · trening: uz uvodni video"),
    # an exercise's words, the day's list, the player's card and its list alike
    "dan.exercise.rest_between": Slot("Odmor između serija:", CAP,
                                      "Online treninzi · vježba: Odmor između serija: (i u izvođenju)", required=True),
    "dan.exercise.rest_after": Slot("Odmor nakon vježbe:", CAP,
                                    "Online treninzi · vježba: Odmor nakon vježbe: (i u izvođenju)", required=True),
    "dan.exercise.no_video": Slot("Vježba još nema videa.", CAP, "Online treninzi · vježba: bez videa (i u izvođenju)"),
    "dan.exercise.rep": Slot("Jedno ponavljanje:", CAP, "Online treninzi · vježba: Jedno ponavljanje: (i u izvođenju)",
                             required=True),
    # a dvoranski programme's empty slot on the day's page (26.11.2026: staff's,
    # no client reaches such a day), its hint after it: "Prazno mjesto · čučanj";
    # since part B of the gym training also a slot's card there, the same words
    # for the same thing (a member's copy of such a day)
    "dan.slot": Slot("Prazno mjesto", CAP, "Online treninzi · trening: Prazno mjesto (dvoranski, trener; i trening "
                     "u dvorani)", required=True),
    "dan.empty": Slot("Trening još nema vježbi.", CAP, "Online treninzi · trening: bez vježbi"),
    "dan.empty_staff": Slot("Trening još nema vježbi — dodaj ih u uređivanju.", CAP,
                            "Online treninzi · trening: bez vježbi (trener)"),
    "dan.history.title": Slot("Povijest", CAP, "Online treninzi · trening: naslov Povijest", required=True),
    "dan.history.sets": Slot("Serije", CAP, "Online treninzi · trening: Serije u povijesti", required=True),
    # ---- the player (trening_player.html): the bar's line, a circuit's
    # round, a normal step, the swap list, the day's list and its dock, the
    # rest bar; the finish screen (trening_kraj.html) and the leave dialog
    # (_pass_leave.html), on both ----
    "player.top.back": Slot("← Natrag", CAP, "Trening · traka: poveznica Natrag", required=True),
    "player.finish": Slot("Završi trening", CAP, "Trening: Završi trening (traka, prozor za izlazak, nedovršen trening)",
                          required=True),
    "player.round.kicker": Slot("Kružni dio", CAP, "Trening · krug: mala oznaka"),
    "player.saved": Slot("✓ Spremljeno", CAP, "Trening: oznaka Spremljeno (vježba i krug)"),
    "player.round.intro": Slot("Vježbe idu jedna za drugom, bez pauze.", CAP, "Trening · krug: uvodna rečenica"),
    "player.round.rest": Slot("Odmor nakon kruga:", CAP, "Trening · krug: Odmor nakon kruga:", required=True),
    "player.col.set": Slot("Set", CAP, "Trening · vježba: stupac Set", required=True),
    "player.col.reps": Slot("Pon.", CAP, "Trening: stupac Pon. (vježba i krug)", required=True),
    "player.col.kg": Slot("Kg", CAP, "Trening: stupac Kg (vježba i krug)", required=True),
    "player.col.sec": Slot("Sek.", CAP, "Trening: stupac Sek. (vježba i krug)", required=True),
    "player.rate.round": Slot("Koliko je bio težak ovaj krug?", CAP, "Trening · krug: pitanje o težini", required=True),
    "player.optional": Slot("(neobavezno)", CAP, "Trening: (neobavezno) (ocjena, osjećaj, komentar)"),
    "player.round.done": Slot("odrađen", CAP, "Trening · krug: gumb, iza broja kruga", required=True),
    "player.round.done_last": Slot("odrađen — završi", CAP, "Trening · krug: gumb zadnjeg kruga, iza broja kruga",
                                   required=True),
    "player.skip": Slot("Preskoči →", CAP, "Trening: poveznica Preskoči (vježba i krug)", required=True),
    "player.skip_last": Slot("Preskoči i završi", CAP, "Trening: poveznica Preskoči i završi (vježba i krug)",
                             required=True),
    "player.step.kicker": Slot("Trenutna vježba", CAP, "Trening · vježba: mala oznaka"),
    "player.step.swapped_for": Slot("Zamjena za:", CAP, "Trening · vježba: Zamjena za:", required=True),
    "player.step.how": Slot("Kako se izvodi", CAP, "Trening · vježba: Kako se izvodi", required=True),
    "player.step.extra_set": Slot("dodatna serija", CAP, "Trening · vježba: oznaka dodatne serije"),
    "player.rate.step": Slot("Koliko je bilo teško?", CAP, "Trening · vježba: pitanje o težini", required=True),
    "player.step.save": Slot("Spremi", CAP, "Trening · vježba: gumb Spremi", required=True),
    "player.step.save_last": Slot("Spremi i završi", CAP, "Trening · vježba: gumb Spremi i završi", required=True),
    "player.swap.toggle": Slot("⇄ Zamijeni vježbu", CAP, "Trening · zamjena: Zamijeni vježbu", required=True),
    "player.swap.title": Slot("Slične vježbe", CAP, "Trening · zamjena: naslov Slične vježbe", required=True),
    "player.swap.back": Slot("Vrati", CAP, "Trening · zamjena: gumb Vrati, prije naziva vježbe", required=True),
    "player.list.title": Slot("Vježbe", CAP, "Trening · popis vježbi: naslov (i na traci dolje)", required=True),
    "player.list.circuit": Slot("kružno", CAP, "Trening · popis vježbi: oznaka kružno"),
    "player.list.swapped": Slot("(zamjena)", CAP, "Trening · popis vježbi: oznaka (zamjena)"),
    "player.rest.head": Slot("Odmor", CAP, "Trening · odmor: oznaka Odmor", required=True),
    "player.rest.go": Slot("Kreni", CAP, "Trening · odmor: oznaka Kreni na kraju odmora", required=True),
    "player.rest.skip": Slot("Preskoči odmor", CAP, "Trening · odmor: gumb Preskoči odmor", required=True),
    "kraj.kicker_done": Slot("Trening odrađen", CAP, "Trening · kraj: mala oznaka"),
    "kraj.kicker_stale": Slot("Nedovršen trening", CAP, "Trening · kraj: mala oznaka nedovršenog treninga"),
    "kraj.stale_tail": Slot("Spremi osvrt ili trening odbaci.", CAP, "Trening · kraj: nedovršen trening, druga rečenica"),
    "kraj.effort": Slot("Napor", CAP, "Trening · kraj: Napor", required=True),
    "kraj.effort_low": Slot("1 = lagano", CAP, "Trening · kraj: uz 1 na ljestvici"),
    "kraj.effort_high": Slot("10 = maksimalno", CAP, "Trening · kraj: uz 10 na ljestvici"),
    "kraj.feeling": Slot("Osjećaj", CAP, "Trening · kraj: Osjećaj", required=True),
    "kraj.note": Slot("Komentar", CAP, "Trening · kraj: polje Komentar", required=True),
    "kraj.note_placeholder": Slot("npr. kilaže, što je išlo dobro/loše", CAP, "Trening · kraj: primjer u komentaru"),
    "kraj.save": Slot("Spremi trening", CAP, "Trening · kraj: gumb Spremi trening", required=True),
    "kraj.back": Slot("Natrag na vježbe", CAP, "Trening · kraj: poveznica Natrag na vježbe", required=True),
    "kraj.drop": Slot("Odbaci trening", CAP, "Trening · kraj: gumb Odbaci trening (i u prozoru za izlazak)", required=True),
    "leave.title": Slot("Završiti trening?", CAP, "Trening · izlazak: naslov prozora", required=True),
    "leave.lead_player": Slot("Trening je u tijeku. Završi ga osvrtom ili ga odbaci — odbačenom se brišu spremljene "
                              "serije ovog pokušaja.", CAP, "Trening · izlazak: tekst za vrijeme vježbi"),
    "leave.lead_kraj": Slot("Osvrt još nije spremljen. Spremi ga i trening je završen, ili trening odbaci — odbačenom "
                            "se brišu spremljene serije.", CAP, "Trening · izlazak: tekst na kraju treninga"),
    "leave.error": Slot("Nije uspjelo — pokušaj ponovno.", CAP, "Trening · izlazak: kad odbacivanje ne uspije",
                        required=True),
    "leave.back": Slot("Natrag na osvrt", CAP, "Trening · izlazak: gumb Natrag na osvrt", required=True),
    # ---- the tab "Dvoranski treninzi" (dvoranski.html, /dvoranski;
    # 27.11.2026, build 2 of roadmap/2026-11-27-dvoranski-treninzi-plan.md):
    # its title and lead, the gate of a member with no gym plan, "Otvoreni
    # treninzi" (an open termin's two buttons; none open, the next termin's
    # caption and the words around the hours, when its training opens, or
    # the empty line and its link), "Trening", one outside a termin (its heading and
    # button; its Datum is the training page's date field, gym.head.date_field),
    # the link to the karton at the page's foot ("Zadnji treninzi", its
    # heading, a row's button and its empty line, went on the evening of
    # 27.11.2026: the tab lists what is active, the karton keeps the record;
    # the link's key stays last_all). The training page's slots print where
    # the tab says the same: an open termin's state line (gym.state.open),
    # a training outside a termin's name (gym.head.outside) and since
    # 28.11.2026 the plan a training staff made counts against
    # (gym.state.counted). Not slots: a termin's title, the dates and times,
    # the window's end, the hours, "3 vježbe", the osvrt's facts ("napor
    # 7/10 · Dobro"), a plan's name and count, and what only staff acting as
    # the member read (a later termin's "Članu se otvara …" and "Pripremi
    # trening", the karton diary's since 7.12.2026, and since 28.11.2026 the
    # form's "Vrijeme (neobavezno)" and "Članarina", the gate's sentence for
    # them: staff's own chrome) ----
    "gym.tab.title": Slot("Dvoranski treninzi", CAP, "Dvoranski treninzi: naslov", required=True),
    "gym.tab.lead": Slot("Ovdje upisuješ svoje treninge u dvorani. Sve što upišeš ostaje u tvom kartonu.", CAP,
                         "Dvoranski treninzi: uvodna rečenica"),
    "gym.tab.no_plan": Slot("Dvoranski treninzi su dio članarine za dvoranu.", CAP,
                            "Dvoranski treninzi: bez članarine za dvoranu"),
    "gym.tab.open_title": Slot("Otvoreni treninzi", CAP, "Dvoranski treninzi · otvoreni: naslov", required=True),
    "gym.tab.fill": Slot("Upiši trening", CAP, "Dvoranski treninzi · otvoreni: gumb Upiši trening", required=True),
    "gym.tab.resume": Slot("Nastavi trening", CAP, "Dvoranski treninzi · otvoreni: gumb Nastavi trening",
                           required=True),
    "gym.tab.next": Slot("Sljedeći termin:", CAP, "Dvoranski treninzi · otvoreni: Sljedeći termin:, prije termina",
                         required=True),
    "gym.tab.next_opens": Slot("— upis se otvara", CAP,
                               "Dvoranski treninzi · otvoreni: kad se otvara upis, prije broja sati"),
    "gym.tab.next_hours": Slot("h prije.", CAP, "Dvoranski treninzi · otvoreni: kad se otvara upis, iza broja sati"),
    "gym.tab.none": Slot("Nemaš otvorenih treninga.", CAP, "Dvoranski treninzi · otvoreni: kad nema otvorenih"),
    "gym.tab.none_link": Slot("Raspored →", CAP, "Dvoranski treninzi · otvoreni: poveznica na raspored",
                              required=True),
    "gym.tab.outside_title": Slot("Trening", CAP, "Dvoranski treninzi · trening bez termina: naslov",
                                  required=True),
    "gym.tab.outside_create": Slot("Dodaj trening", CAP, "Dvoranski treninzi · trening bez termina: gumb Dodaj trening",
                                   required=True),
    "gym.tab.last_all": Slot("Svi tvoji treninzi su u kartonu →", CAP, "Dvoranski treninzi: poveznica na karton",
                             required=True),
    # ---- the gym training (karton_trening.html and its osvrt,
    # karton_trening_osvrt.html; 26.11.2026, build 3 of
    # roadmap/2026-11-26-gym-training-plan.md; since 27.11.2026, build 1 of
    # roadmap/2026-11-27-dvoranski-treninzi-plan.md, a row of blocks, Stanica
    # and Kružni set, on the online player's layout at /dvoranski/…). Where
    # the same words do the same job as in the player (the set log's headers,
    # the rating's question, the rest bar, "Kako se izvodi", "Završi
    # trening", "← Natrag", a Krug's "odrađen", "✓ Spremljeno"), on the day
    # page ("Jedno ponavljanje:", "Kreni") or on its finish screen (the
    # osvrt's Napor, Osjećaj, Komentar, "Spremi trening"), that slot prints in
    # both: player.*, dan.*, kraj.*. Not slots: the date and the time, the
    # window's end ("četvrtka 26.11. u ponoć"), a sentence around a count
    # ("Stanica 2 od 6", "Krug 2 od 4", "Stanica 1", "6 stanica", "4 vježbe ·
    # krug 2/4"), a mark ("2/3"), a set's and the plan's numbers, the osvrt's
    # facts ("napor 7/10 · Dobro"), the record's lines (the model's words) ----
    "gym.head.kicker": Slot("Trening u dvorani", CAP, "Trening u dvorani: mala oznaka"),
    "gym.head.outside": Slot("Trening", CAP, "Trening u dvorani: naslov treninga bez termina",
                             required=True),
    "gym.head.date_change": Slot("promijeni datum", CAP, "Trening u dvorani: gumb promijeni datum", required=True),
    "gym.head.date_field": Slot("Datum", CAP, "Trening u dvorani: polje Datum", required=True),
    "gym.head.date_save": Slot("Spremi", CAP, "Trening u dvorani: gumb Spremi datum", required=True),
    # the state's line under the date: the window's end after the first (code;
    # its words a caption before a value, so required); the other two whole
    # sentences, which emptied print no line
    "gym.state.open": Slot("Upis je otvoren do", CAP, "Trening u dvorani · stanje: Upis je otvoren do, prije dana",
                           required=True),
    "gym.state.closed": Slot("Upis je zatvoren — trener ga i dalje može urediti.", CAP,
                             "Trening u dvorani · stanje: upis zatvoren"),
    "gym.state.staff": Slot("Za člana je upis zatvoren; uređuješ kao trener.", CAP,
                            "Trening u dvorani · stanje: trener izvan članova roka"),
    # since 28.11.2026: a training staff made outside a termin counts against
    # one of the member's gym plans (GymTraining.plan), said under its date
    # and on the tab's card, "Broji se u članarinu: Grupni trening." (the
    # plan's name the app's, PLAN_LABELS; the words a caption before a value)
    "gym.state.counted": Slot("Broji se u članarinu:", CAP,
                              "Trening u dvorani · stanje: Broji se u članarinu:, prije članarine", required=True),
    # the template chooser (a training with no block; "Promijeni predložak"
    # at the page's foot before the first tick): its heading, the line over
    # "+ Stanica" / "+ Kružni set" (its "sam/a" read as the member's), the
    # foot's pill; a template's title and facts are its row's and the model's
    "gym.chooser.title": Slot("Odaberi predložak", CAP, "Trening u dvorani · predložak: naslov Odaberi predložak",
                              required=True),
    "gym.chooser.own": Slot("ili složi sam/a:", CAP, "Trening u dvorani · predložak: ili složi sam/a"),
    "gym.chooser.change": Slot("Promijeni predložak", CAP, "Trening u dvorani · predložak: gumb Promijeni predložak",
                               required=True),
    # a block's shared words: "+ Stanica", "+ Kružni set" (the chooser, the
    # "what next" card, the overview's end), "Nastavi trening", "Uredi", the
    # Kružni set's name (its card's kicker, its overview row's label) and the
    # "what next" card's sentence
    "gym.add.station": Slot("+ Stanica", CAP, "Trening u dvorani: gumb + Stanica", required=True),
    "gym.add.circuit": Slot("+ Kružni set", CAP, "Trening u dvorani: gumb + Kružni set", required=True),
    "gym.next": Slot("Nastavi trening", CAP, "Trening u dvorani: gumb Nastavi trening", required=True),
    "gym.block.edit": Slot("Uredi", CAP, "Trening u dvorani: gumb Uredi (stanica, kružni set)", required=True),
    "gym.block.circuit": Slot("Kružni set", CAP, "Trening u dvorani: oznaka Kružni set (kartica, pregled)"),
    "gym.whatnext": Slot("Sve je odrađeno — dodaj stanicu ili kružni set, ili završi trening.", CAP,
                         "Trening u dvorani: sve odrađeno, što dalje"),
    # the fields: a Stanica's form (Vježba … Komentar) and a Kružni set's rows
    # (Vježba, Ponavljanja, Opterećenje, Vrijeme), one slot each
    "gym.form.exercise": Slot("Vježba", CAP, "Trening u dvorani · polja: Vježba", required=True),
    "gym.form.sets": Slot("Serije", CAP, "Trening u dvorani · zadano: polje Serije", required=True),
    "gym.form.reps": Slot("Ponavljanja", CAP, "Trening u dvorani · zadano: polje Ponavljanja", required=True),
    "gym.form.weight": Slot("Opterećenje (kg)", CAP, "Trening u dvorani · polja: Opterećenje (kg)", required=True),
    "gym.form.rest": Slot("Pauza (s)", CAP, "Trening u dvorani · zadano: polje Pauza", required=True),
    "gym.form.time": Slot("Vrijeme (s)", CAP, "Trening u dvorani · polja: Vrijeme (s)", required=True),
    "gym.form.comment": Slot("Komentar", CAP, "Trening u dvorani · polja: Komentar", required=True),
    "gym.form.save": Slot("Spremi", CAP, "Trening u dvorani · zadano: gumb Spremi", required=True),
    # a Stanica started: its set table's "+ serija", the no-JS "Spremi", a
    # tick not saved, "Odrađeno:" (an exercise gone from the library), its removal
    "gym.station.remove": Slot("Ukloni stanicu", CAP, "Trening u dvorani · stanica: gumb Ukloni stanicu",
                               required=True),
    "gym.card.add_set": Slot("+ serija", CAP, "Trening u dvorani · vježba: gumb + serija", required=True),
    "gym.card.save": Slot("Spremi", CAP, "Trening u dvorani · vježba: gumb Spremi (bez JavaScripta)", required=True),
    "gym.card.failed": Slot("Nije spremljeno — pokušaj ponovno.", CAP,
                            "Trening u dvorani · vježba: kad se kvačica ne spremi", required=True),
    "gym.card.done": Slot("Odrađeno:", CAP, "Trening u dvorani · vježba: Odrađeno:, prije serija", required=True),
    # a Kružni set: its setup's "+ vježba", Krugova and its pause, "− krug"
    # / "+ krug", a saved Krug's "Spremi izmjene", its rating's question
    # (once its last Krug is saved), its removal
    "gym.circuit.add_row": Slot("+ vježba", CAP, "Trening u dvorani · kružni set: gumb + vježba", required=True),
    "gym.circuit.rounds": Slot("Krugova", CAP, "Trening u dvorani · kružni set: polje Krugova", required=True),
    "gym.circuit.rest": Slot("Pauza nakon kruga (s)", CAP, "Trening u dvorani · kružni set: polje Pauza nakon kruga",
                             required=True),
    "gym.circuit.minus": Slot("− krug", CAP, "Trening u dvorani · kružni set: gumb − krug", required=True),
    "gym.circuit.plus": Slot("+ krug", CAP, "Trening u dvorani · kružni set: gumb + krug", required=True),
    "gym.circuit.correct": Slot("Spremi izmjene", CAP, "Trening u dvorani · kružni set: gumb Spremi izmjene",
                                required=True),
    "gym.circuit.rate": Slot("Koliko je bio težak ovaj kružni set?", CAP,
                             "Trening u dvorani · kružni set: pitanje o težini", required=True),
    "gym.circuit.remove": Slot("Ukloni kružni set", CAP, "Trening u dvorani · kružni set: gumb Ukloni kružni set",
                               required=True),
    # the overview (#pregled, and the phone's pill to it): its heading, an
    # empty block's word
    "gym.overview.title": Slot("Pregled", CAP, "Trening u dvorani · pregled: naslov (i na traci dolje)",
                               required=True),
    "gym.overview.empty_station": Slot("prazna", CAP, "Trening u dvorani · pregled: prazna stanica"),
    "gym.overview.empty_circuit": Slot("prazan", CAP, "Trening u dvorani · pregled: prazan kružni set"),
    # the osvrt once saved, and the page's foot
    "gym.done.title": Slot("Osvrt", CAP, "Trening u dvorani · kraj: naslov spremljenog osvrta", required=True),
    "gym.done.edit": Slot("Uredi osvrt", CAP, "Trening u dvorani · kraj: gumb Uredi osvrt", required=True),
    "gym.foot.empty": Slot("Isprazni trening", CAP, "Trening u dvorani · kraj: gumb Isprazni trening", required=True),
    "gym.foot.delete": Slot("Obriši trening", CAP, "Trening u dvorani · kraj: gumb Obriši trening", required=True),
    # the osvrt's page (its fields the finish screen's: kraj.*)
    "gym.osvrt.kicker": Slot("Osvrt na trening", CAP, "Trening u dvorani · osvrt: mala oznaka"),
    "gym.osvrt.back": Slot("Natrag na trening", CAP, "Trening u dvorani · osvrt: poveznica Natrag na trening",
                           required=True),
    # the confirms (base.html's #confirmDlg): a Kružni set's row that holds a
    # set (remove_*), emptying, deleting, a Stanica or a Kružni set that holds
    # a set, a template applied while an exercise is chosen
    "gym.confirm.remove_title": Slot("Ukloniti vježbu?", CAP, "Trening u dvorani · uklanjanje vježbe: naslov",
                                     required=True),
    "gym.confirm.remove_text": Slot("Upisane serije ove vježbe se brišu.", CAP,
                                    "Trening u dvorani · uklanjanje vježbe: tekst", required=True),
    "gym.confirm.remove_cta": Slot("Ukloni vježbu", CAP, "Trening u dvorani · uklanjanje vježbe: gumb", required=True),
    "gym.confirm.empty_title": Slot("Isprazniti trening?", CAP, "Trening u dvorani · pražnjenje: naslov", required=True),
    "gym.confirm.empty_text": Slot("Sve vježbe i upisane serije ovog treninga se brišu.", CAP,
                                   "Trening u dvorani · pražnjenje: tekst", required=True),
    "gym.confirm.empty_cta": Slot("Isprazni", CAP, "Trening u dvorani · pražnjenje: gumb", required=True),
    "gym.confirm.delete_title": Slot("Obrisati trening?", CAP, "Trening u dvorani · brisanje: naslov", required=True),
    "gym.confirm.delete_text": Slot("Trening se briše sa svim vježbama, serijama i osvrtom.", CAP,
                                    "Trening u dvorani · brisanje: tekst", required=True),
    "gym.confirm.delete_cta": Slot("Obriši trening", CAP, "Trening u dvorani · brisanje: gumb", required=True),
    "gym.confirm.station_title": Slot("Ukloniti stanicu?", CAP, "Trening u dvorani · uklanjanje stanice: naslov",
                                      required=True),
    "gym.confirm.station_text": Slot("Upisane serije ove stanice se brišu.", CAP,
                                     "Trening u dvorani · uklanjanje stanice: tekst", required=True),
    "gym.confirm.station_cta": Slot("Ukloni stanicu", CAP, "Trening u dvorani · uklanjanje stanice: gumb",
                                    required=True),
    "gym.confirm.circuit_title": Slot("Ukloniti kružni set?", CAP, "Trening u dvorani · uklanjanje kružnog seta: naslov",
                                      required=True),
    "gym.confirm.circuit_text": Slot("Upisani krugovi ovog kružnog seta se brišu.", CAP,
                                     "Trening u dvorani · uklanjanje kružnog seta: tekst", required=True),
    "gym.confirm.circuit_cta": Slot("Ukloni kružni set", CAP, "Trening u dvorani · uklanjanje kružnog seta: gumb",
                                    required=True),
    "gym.confirm.template_title": Slot("Zamijeniti predložak?", CAP, "Trening u dvorani · zamjena predloška: naslov",
                                       required=True),
    "gym.confirm.template_text": Slot("Odabrane vježbe se brišu.", CAP, "Trening u dvorani · zamjena predloška: tekst",
                                      required=True),
    "gym.confirm.template_cta": Slot("Zamijeni predložak", CAP, "Trening u dvorani · zamjena predloška: gumb",
                                     required=True),
    # ---- the gym's tablet (17.12.2026): what a member reads on a termin's
    # window locked for the gym (_tablet.html; the owner: "people can use the
    # tablet instead of their phones to track their trainings"). Staff's own
    # chrome there (the lock, "Termin", "Termini danas", "Otključaj") is fixed
    # text. tablet.*, not gym.*: the training page's own count of gym.* stays
    # (tests/test_gym.py). The refusal is required, as a failed save's is ----
    "tablet.pick": Slot("Odaberi svoje ime i upiši svoj trening.", CAP,
                        "Trening u dvorani · tablet: rečenica iznad imena"),
    "tablet.nobody": Slot("Na ovom terminu još nema nikoga.", CAP, "Trening u dvorani · tablet: termin bez ikoga"),
    "tablet.none_today": Slot("Danas nema termina.", CAP, "Trening u dvorani · tablet: dan bez termina"),
    "tablet.osvrt": Slot("Osvrt na trening upiši na svom mobitelu.", CAP,
                         "Trening u dvorani · tablet: umjesto gumba Završi trening"),
    "tablet.refused": Slot("Nije spremljeno — odaberi svoje ime i pokušaj ponovno.", CAP,
                           "Trening u dvorani · tablet: kad se nešto ne smije spremiti", required=True),
    # ---- the profile (profil.html) ----
    "profil.head.title": Slot("Profil", CAP, "Profil: naslov", required=True),
    "profil.head.lead": Slot("Tvoji osnovni podaci — vidi ih samo trener.", CAP, "Profil: uvodna rečenica"),
    "profil.welcome": Slot("Dobrodošao/la! Dopuni osnovne podatke da te trener zna voditi — treba nam minuta.", CAP,
                           "Profil: dobrodošlica pri prvoj prijavi"),
    "profil.form.name": Slot("Ime", CAP, "Profil: polje Ime", required=True),
    "profil.form.last": Slot("Prezime", CAP, "Profil: polje Prezime", required=True),
    "profil.form.born": Slot("Datum rođenja", CAP, "Profil: polje Datum rođenja", required=True),
    # "Spol" (27.11.2026, optional, models.SEXES: the slash forms of what the
    # member reads resolved by it, grammar.gendered): the field's label, its
    # none option (a select's words: printed plain, edited on /tekstovi); no
    # line under the field since 30.11.2026 (profil.form.sex_hint until then)
    # asked of everyone since 3.12.2026 (the sign-up, the profile, the step
    # before the questionnaire, each with these words): "Odaberi…" stands in
    # the select until one is chosen, and the third answer is .sex_none's
    "profil.form.sex": Slot("Spol", CAP, "Profil i registracija: polje Spol", required=True),
    "profil.form.sex_choose": Slot("Odaberi…", CAP, "Profil i registracija: polje Spol prije odabira", required=True),
    "profil.form.sex_none": Slot("Ne želim navesti", CAP, "Profil, registracija i upitnik: Spol, treći odgovor",
                                 required=True),
    "profil.form.phone": Slot("Telefon (neobavezno)", CAP, "Profil: polje Telefon", required=True),
    "profil.form.phone_placeholder": Slot("09x xxx xxxx", CAP, "Profil: primjer u polju Telefon"),
    # (no height since 26.11.2026: the karton's, karton.weight.height_*)
    "profil.form.save": Slot("Spremi podatke", CAP, "Profil: gumb Spremi podatke", required=True),
    "profil.account.title": Slot("Račun", CAP, "Profil · račun: naslov", required=True),
    "profil.account.since": Slot("Registriran/a od", CAP, "Profil · račun: Registriran/a od, prije datuma"),
    # (7.12.2026) an account with no password (made by a sign-in with
    # Google, or one whose password Google's first sign-in cancelled): how
    # he gets one
    "profil.account.google": Slot("Prijavljuješ se Googleom. Lozinku možeš postaviti preko „Zaboravljena lozinka“ "
                                  "na stranici za prijavu.", CAP, "Profil · račun: prijava Googleom, bez lozinke"),
    # notifications (30.11.2026): the card, one of its states at a time
    "profil.push.title": Slot("Obavijesti", CAP, "Profil · obavijesti: naslov", required=True),
    "profil.push.lead": Slot("Na ovaj uređaj: kad ti trener odgovori ili pošalje obavijest, dan prije treninga i kad "
                             "članarina uskoro ističe. Email i dalje stiže.", CAP, "Profil · obavijesti: objašnjenje"),
    "profil.push.on": Slot("Uključi obavijesti", CAP, "Profil · obavijesti: gumb Uključi", required=True),
    "profil.push.is_on": Slot("✓ Uključene na ovom uređaju", CAP, "Profil · obavijesti: uključene", required=True),
    "profil.push.test": Slot("Pošalji probnu", CAP, "Profil · obavijesti: gumb Pošalji probnu", required=True),
    "profil.push.off": Slot("Isključi", CAP, "Profil · obavijesti: gumb Isključi", required=True),
    "profil.push.sent": Slot("Probna obavijest je poslana.", CAP, "Profil · obavijesti: probna poslana", required=True),
    "profil.push.wait": Slot("Pričekaj nekoliko sekundi pa pokušaj ponovno.", CAP,
                             "Profil · obavijesti: probna prečesto", required=True),
    "profil.push.failed": Slot("Nije uspjelo. Provjeri vezu i pokušaj ponovno.", CAP,
                               "Profil · obavijesti: nije uspjelo", required=True),
    "profil.push.blocked": Slot("Obavijesti su za ovu aplikaciju blokirane. Dopusti ih u postavkama uređaja ili "
                                "preglednika pa se vrati ovamo.", CAP, "Profil · obavijesti: blokirane", required=True),
    "profil.push.ios": Slot("Na iPhoneu i iPadu obavijesti rade samo u aplikaciji na početnom zaslonu. U Safariju "
                            "odaberi Podijeli, zatim „Dodaj na početni zaslon”, otvori QMT odande i vrati se na "
                            "profil. Treba ti iOS 16.4 ili noviji.", CAP, "Profil · obavijesti: iPhone izvan aplikacije",
                            required=True),
    "profil.push.none": Slot("Ovaj preglednik ne podržava obavijesti. Podsjetnici ti stižu emailom.", CAP,
                             "Profil · obavijesti: preglednik bez podrške", required=True),
    # his Google Calendar (8.12.2026, the owner: "Lets start with step B
    # then", and of the private link of 7.12.2026 the same day: "I prefer
    # google only, remove it completely"; its texts went with it): the card
    # "Kalendar" (app._google_block), its caption; not connected, its lead
    # and the card's one filled button; connected, the words before the
    # Google account's address and the quiet "Odspoji" with what it asks
    # first; broken, the sentence and "Poveži ponovno" (the two buttons the
    # raspored's card prints too) ...
    "profil.kalendar.title": Slot("Kalendar", CAP, "Profil · kalendar: naslov", required=True),
    "profil.kalendar.g_lead": Slot("Poveži svoj Google račun i svaki rezervirani termin upisuje se u tvoj Google "
                                   "kalendar odmah, a otkazani nestaje. Aplikacija radi samo sa svojim kalendarom i "
                                   "ne vidi tvoje druge događaje.", CAP,
                                   "Profil · kalendar · Google: objašnjenje dok nije povezan"),
    "profil.kalendar.g_connect": Slot("Poveži Google kalendar", CAP,
                                      "Profil · kalendar · Google: gumb Poveži Google kalendar (i na Rasporedu)",
                                      required=True),
    "profil.kalendar.g_on": Slot("Povezano s računom", CAP,
                                 "Profil · kalendar · Google: povezan, riječi ispred adrese Google računa"),
    "profil.kalendar.g_off": Slot("Odspoji", CAP, "Profil · kalendar · Google: gumb Odspoji", required=True),
    "profil.kalendar.g_off_title": Slot("Odspojiti Google kalendar?", CAP,
                                        "Profil · kalendar · Google · odspajanje: naslov potvrde", required=True),
    "profil.kalendar.g_off_text": Slot("Kalendar s tvojim terminima uklanja se iz tvog Google kalendara.", CAP,
                                       "Profil · kalendar · Google · odspajanje: tekst potvrde", required=True),
    "profil.kalendar.g_off_cta": Slot("Odspoji", CAP, "Profil · kalendar · Google · odspajanje: gumb potvrde",
                                      required=True),
    "profil.kalendar.g_broken": Slot("Veza s Google kalendarom je prekinuta. Poveži ga ponovno.", CAP,
                                     "Profil · kalendar · Google: veza prekinuta"),
    "profil.kalendar.g_again": Slot("Poveži ponovno", CAP,
                                    "Profil · kalendar · Google: gumb Poveži ponovno (i na Rasporedu)", required=True),
    # ... and what his Google Calendar shows (gcal_sync.TEXT_KEYS), as a
    # guest reads it (no slash form resolved by his sex: an event says
    # nothing of him): the name of the calendar the app makes in his Google
    # account, and of every termin's event the studio's address and the line
    # before the raspored's address that says changes are the app's
    "profil.kalendar.name": Slot("QMT termini", CAP, "Profil · kalendar: ime kalendara u Google kalendaru",
                                 required=True),
    "profil.kalendar.location": Slot("Virovska ulica 1, 10040 Zagreb", CAP,
                                     "Profil · kalendar: adresa termina u Google kalendaru"),
    "profil.kalendar.description": Slot("Termin otkazuješ ili mijenjaš u aplikaciji:", CAP,
                                        "Profil · kalendar: opis termina u Google kalendaru, ispred adrese rasporeda"),
    "profil.link": Slot("Moja članarina — planovi, uplate i računi →", CAP, "Profil: poveznica na Moja članarina",
                        required=True),
    # ---- logging in and signing up: the pages (login.html, signup.html,
    # forgot.html, reset.html, verify_sent.html) and base.html's login
    # window; the words the page and the window share are one slot ----
    "auth.email": Slot("Email", CAP, "Prijava i registracija: polje Email (stranice i prozor)", required=True),
    "auth.password": Slot("Lozinka", CAP, "Prijava: polje Lozinka (stranica i prozor)", required=True),
    "auth.forgot_link": Slot("Zaboravljena lozinka?", CAP, "Prijava: poveznica Zaboravljena lozinka (stranica i prozor)",
                             required=True),
    "auth.login.title": Slot("Prijava", CAP, "Prijava: naslov (i kartica u prozoru)", required=True),
    "auth.login.lead": Slot("Quality Movement Training — rezervacija termina.", CAP, "Prijava: uvodna rečenica"),
    "auth.login.submit": Slot("Prijavi se", CAP, "Prijava: gumb Prijavi se (stranica i prozor)", required=True),
    "auth.login.no_account": Slot("Nemaš račun?", CAP, "Prijava: Nemaš račun?, prije poveznice"),
    "auth.login.signup_link": Slot("Registriraj se", CAP, "Prijava: poveznica Registriraj se", required=True),
    "auth.login.invite_only": Slot("— samo uz poziv trenera", CAP, "Prijava: iza poveznice, samo uz poziv"),
    "auth.closed": Slot("Registracija novih članova je trenutno zatvorena.", CAP,
                        "Prijava i registracija: registracija zatvorena (obje stranice)"),
    "auth.signup.title": Slot("Registracija", CAP, "Registracija: naslov (i kartica u prozoru)", required=True),
    "auth.signup.lead_open": Slot("Otvori račun, odaberi članarinu i rezerviraj prvi termin.", CAP,
                                  "Registracija: uvodna rečenica (otvorena registracija)"),
    "auth.signup.invite": Slot("Račun zasad mogu otvoriti samo pozvani članovi — javi se treneru za pozivnicu.", CAP,
                               "Registracija: samo uz poziv (stranica i prozor)"),
    "auth.signup.name": Slot("Ime (neobavezno)", CAP, "Registracija: polje Ime (stranica i prozor)", required=True),
    "auth.signup.name_placeholder": Slot("npr. Ivan Horvat", CAP, "Registracija: primjer u polju Ime (stranica i prozor)"),
    "auth.signup.password": Slot("Lozinka (barem 8 znakova)", CAP, "Registracija: polje Lozinka (stranica i prozor)",
                                 required=True),
    "auth.signup.submit": Slot("Otvori račun", CAP, "Registracija: gumb Otvori račun (stranica i prozor)", required=True),
    "auth.signup.have_account": Slot("Već imaš račun?", CAP, "Registracija: Već imaš račun?, prije poveznice"),
    # under the button (6.12.2026): what opening an account accepts, the two pages linked
    "auth.signup.legal_a": Slot("Otvaranjem računa prihvaćaš", CAP, "Registracija: prije poveznice na uvjete", required=True),
    "auth.signup.legal_terms": Slot("Uvjete korištenja", CAP, "Registracija: poveznica na uvjete", required=True),
    "auth.signup.legal_b": Slot("Kako postupamo s tvojim podacima, piše u", CAP,
                                "Registracija: prije poveznice na zaštitu podataka", required=True),
    "auth.signup.legal_privacy": Slot("Obavijesti o zaštiti osobnih podataka", CAP,
                                      "Registracija: poveznica na zaštitu podataka", required=True),
    "auth.signup.login_link": Slot("Prijavi se", CAP, "Registracija: poveznica Prijavi se", required=True),
    "auth.forgot.title": Slot("Nova lozinka", CAP, "Zaboravljena lozinka: naslov", required=True),
    "auth.forgot.lead": Slot("Upiši email — poslat ćemo ti link za postavljanje nove lozinke.", CAP,
                             "Zaboravljena lozinka: uvodna rečenica"),
    "auth.forgot.submit": Slot("Pošalji link", CAP, "Zaboravljena lozinka: gumb Pošalji link", required=True),
    "auth.back_to_login": Slot("← natrag na prijavu", CAP,
                               "Zaboravljena lozinka: poveznica natrag na prijavu (i na Provjeri email)", required=True),
    "auth.reset.title": Slot("Postavi novu lozinku", CAP, "Nova lozinka: naslov", required=True),
    "auth.reset.lead": Slot("Link vrijedi sat vremena i može se iskoristiti jednom.", CAP, "Nova lozinka: uvodna rečenica"),
    "auth.reset.password": Slot("Nova lozinka (barem 8 znakova)", CAP, "Nova lozinka: polje Nova lozinka", required=True),
    "auth.reset.submit": Slot("Spremi lozinku", CAP, "Nova lozinka: gumb Spremi lozinku", required=True),
    "auth.verify.title": Slot("Provjeri email", CAP, "Provjeri email: naslov", required=True),
    "auth.verify.sent_to": Slot("Poslali smo link za potvrdu na", CAP, "Provjeri email: prije adrese"),
    "auth.verify.click": Slot("Klikni ga i račun je spreman — link vrijedi", CAP, "Provjeri email: koliko vrijedi link"),
    "auth.verify.hours": Slot("24 sata", CAP, "Provjeri email: 24 sata (podebljano)"),
    "auth.verify.reset_valid": Slot("Link vrijedi", CAP, "Provjeri email · nova lozinka: koliko vrijedi link"),
    "auth.verify.reset_hours": Slot("1 sat", CAP, "Provjeri email · nova lozinka: 1 sat (podebljano)"),
    # the verification link's page (verify.html, 6.12.2026, the second
    # security review: a link alone verified the account, whoever's password
    # it held): the account's password asked beside the link; its label is
    # the login's (auth.password). auth.confirm.*, as auth.verify.* is the
    # "Provjeri email" page's
    "auth.confirm.title": Slot("Potvrdi email", CAP, "Potvrdi email: naslov", required=True),
    "auth.confirm.lead": Slot("Upiši lozinku iz registracije i potvrdi email.", CAP, "Potvrdi email: uvodna rečenica"),
    "auth.confirm.submit": Slot("Potvrdi i prijavi se", CAP, "Potvrdi email: gumb Potvrdi i prijavi se", required=True),
    "auth.confirm.reset": Slot("Ne znaš lozinku?", CAP, "Potvrdi email: Ne znaš lozinku?, prije poveznice"),
    "auth.confirm.reset_link": Slot("Postavi novu", CAP, "Potvrdi email: poveznica Postavi novu", required=True),
    "auth.modal.title": Slot("Dobrodošli natrag", CAP, "Prozor prijave: naslov", required=True),
    # since 30.11.2026: a line under the title, what a plan's button goes on
    # to ("Nastavljaš na: Reformer", the plan's name code), and, while
    # registration is closed, whom to ask for an account (the studio's number)
    "auth.modal.lead": Slot("Prijavi se za termine, članarinu i treninge.", CAP, "Prozor prijave: rečenica ispod naslova"),
    "auth.modal.for": Slot("Nastavljaš na:", CAP, "Prozor prijave: prije naziva odabranog plana", required=True),
    "auth.modal.ask": Slot("Nemaš račun? Javi nam se:", CAP, "Prijava: tko nema račun, prije telefona (prozor i stranica)",
                           required=True),
    "auth.modal.title_signup": Slot("Otvori račun", CAP, "Prozor prijave: naslov na kartici Registracija", required=True),
    # logging in with Google (7.12.2026, while it is switched on:
    # config.google_login): the word over its button and the button (the
    # login's page and window, the sign-up's page), the one sentence of every
    # failure (on /login), and the sign-up's completion page's line before
    # the Google account's address
    "auth.google.or": Slot("ili", CAP, "Prijava · Google: riječ iznad gumba (stranice i prozor)"),
    "auth.google.go": Slot("Nastavi s Googleom", CAP, "Prijava · Google: gumb Nastavi s Googleom (stranice i prozor)",
                           required=True),
    "auth.google.failed": Slot("Prijava Googleom nije uspjela. Pokušaj ponovno.", CAP,
                               "Prijava · Google: kad prijava Googleom ne uspije", required=True),
    "auth.google.as": Slot("Prijavljuješ se Google računom", CAP,
                           "Registracija · Google: prije adrese Google računa (dovršetak registracije)"),
    # ---- the app's own pieces: a plan's door (PLAN_LINKS' pages: the
    # button an owner of the plan gets on /moja-clanarina and on the
    # landing), base.html's error alert's link, the install banner, the
    # confirm dialog's default words, the osvrt prompt after a login, the
    # error page (error.html) and the Mjesečno / Godišnje switch
    # (_period.html; _tiers.html prints a count and an amount alone) ----
    "app.door.raspored": Slot("Rezerviraj termin", CAP, "Aplikacija · vrata plana: termini (Moja članarina, Početna)",
                              required=True),
    "app.door.online": Slot("Otvori online treninge", CAP, "Aplikacija · vrata plana: online (Moja članarina, Početna)",
                            required=True),
    "app.door.prehrana": Slot("Otvori prehranu", CAP, "Aplikacija · vrata plana: prehrana (Moja članarina, Početna)",
                              required=True),
    "app.alert.prices": Slot("Pogledaj cjenik →", CAP, "Aplikacija · poruka bez članarine: poveznica na cjenik",
                             required=True),
    "app.install.title": Slot("Dodaj na početni zaslon", CAP, "Aplikacija · instalacija: naslov", required=True),
    "app.install.lead": Slot("Raspored i karton jednim dodirom, kao aplikacija.", CAP, "Aplikacija · instalacija: tekst"),
    "app.install.ios_press": Slot("Pritisni", CAP, "Aplikacija · instalacija (iPhone): korak 1, prije Podijeli"),
    "app.install.ios_share": Slot("Podijeli", CAP, "Aplikacija · instalacija (iPhone): Podijeli (podebljano)"),
    "app.install.ios_where": Slot("u pregledniku", CAP, "Aplikacija · instalacija (iPhone): korak 1, iza ikone"),
    "app.install.android_menu": Slot("Otvori izbornik preglednika", CAP, "Aplikacija · instalacija (Android): korak 1"),
    "app.install.pick": Slot("Odaberi", CAP, "Aplikacija · instalacija: korak 2, prije stavke"),
    "app.install.pick_item": Slot("„Dodaj na početni zaslon”", CAP, "Aplikacija · instalacija: korak 2, stavka (podebljano)"),
    "app.install.ok": Slot("U redu", CAP, "Aplikacija · instalacija: gumb U redu", required=True),
    "app.install.go": Slot("Instaliraj", CAP, "Aplikacija · instalacija: gumb Instaliraj", required=True),
    # the phone reminder (26.11.2026, the owner: "if a user didnt give it,
    # when he opens the app a popup reminder should appear"): the install
    # banner's card for a member with no phone number
    "app.phone.title": Slot("Dodaj broj mobitela", CAP, "Aplikacija · broj mobitela: naslov", required=True),
    "app.phone.lead": Slot("Da ti se trener može javiti ako se termin promijeni.", CAP,
                           "Aplikacija · broj mobitela: tekst"),
    "app.phone.go": Slot("Upiši broj", CAP, "Aplikacija · broj mobitela: gumb Upiši broj", required=True),
    # the notifications reminder (5.12.2026, the owner: "send a notification
    # to the users just like we notify them to add a phone number and ask
    # them to turn on notifications every month"): its button switches them
    # on in this browser, there and then
    "app.push.title": Slot("Uključi obavijesti", CAP, "Aplikacija · obavijesti: naslov", required=True),
    "app.push.lead": Slot("Javit ćemo ti kad ti trener odgovori ili pošalje obavijest, dan prije treninga i kad "
                          "članarina uskoro ističe.", CAP, "Aplikacija · obavijesti: tekst"),
    "app.push.go": Slot("Uključi", CAP, "Aplikacija · obavijesti: gumb Uključi", required=True),
    "app.push.done": Slot("✓ Obavijesti su uključene na ovom uređaju.", CAP, "Aplikacija · obavijesti: uključene",
                          required=True),
    "app.push.failed": Slot("Nije uspjelo. Možeš ih uključiti u profilu, pod Obavijesti.", CAP,
                            "Aplikacija · obavijesti: nije uspjelo", required=True),
    "app.confirm.title": Slot("Jesi li siguran/na?", CAP, "Aplikacija · potvrda: naslov kad stranica ne kaže svoj",
                              required=True),
    "app.confirm.cancel": Slot("Odustani", CAP, "Aplikacija · potvrda: gumb Odustani", required=True),
    "app.confirm.go": Slot("Potvrdi", CAP, "Aplikacija · potvrda: gumb kad stranica ne kaže svoj", required=True),
    "app.feedback.title": Slot("Kako je bilo?", CAP, "Aplikacija · osvrt nakon prijave: naslov", required=True),
    "app.feedback.one": Slot("Jedan odrađen termin još čeka tvoj osvrt.", CAP,
                             "Aplikacija · osvrt nakon prijave: jedan termin čeka osvrt"),
    "app.feedback.note": Slot("Kratko: napor, osjećaj i komentar — pomaže treneru posložiti sljedeći trening.", CAP,
                              "Aplikacija · osvrt nakon prijave: tekst"),
    "app.feedback.later": Slot("Kasnije", CAP, "Aplikacija · osvrt nakon prijave: gumb Kasnije", required=True),
    "app.feedback.fill": Slot("Ispuni osvrt", CAP, "Aplikacija · osvrt nakon prijave: gumb Ispuni osvrt", required=True),
    "app.error.back": Slot("← Na raspored", CAP, "Aplikacija · stranica greške: poveznica Na raspored", required=True),
    # the switch's words: edited on /tekstovi only (printed plain, no box):
    # in edit mode the switch must keep switching, the yearly prices behind
    # it being edited in place
    "period.month": Slot("Mjesečno", CAP, "Mjesečno / Godišnje: gumb Mjesečno", required=True),
    "period.year": Slot("Godišnje", CAP, "Mjesečno / Godišnje: gumb Godišnje", required=True),
}

# The karton's texts by area (25.11.2026), in the page's order: the caption
# each area has in the panel "Svi tekstovi kartona" at the bottom of a staff
# member's own karton in edit mode (karton.html), which lists every
# karton.* slot under its area's caption, so the texts only a member, the
# trainer's view or a confirm dialog shows are in his reach too.
KARTON_AREAS = {"head": "Zaglavlje", "upitnik": "Upitnik", "limits": "Ograničenja i bolovi",
                "weight": "Tjelesna kompozicija", "photos": "Napredak — fotografije", "maxes": "Procijenjeni maksimumi",
                "history": "Povijest vježbe",
                "termini": "Nadolazeći termini", "diary": "Dnevnik treninga", "outside": "Trening bez termina",
                "osvrt": "Osvrt na trening", "confirm": "Prozori za potvrdu",
                "staff": "Pogled trenera i karton osoblja"}
# (caption, the area's keys in registry order) per area, for the panel
KARTON_PANEL = tuple((caption, tuple(key for key in SLOTS if key.startswith(f"karton.{area}.")))
                     for area, caption in KARTON_AREAS.items())

# /tekstovi (25.11.2026, Admin ▾ → Tekstovi): every plain text of the app
# on one page, the ones only a member or a guest ever sees among them, so
# the editor reaches each. By page, in the nav's order, each page by area,
# from the keys' prefixes: (the page's caption, the address a staff member
# opens it at or None, whether the page has lists, tables or cards of its
# own besides, ((the area's caption, its prefixes), …)). A key goes to the
# first area, in this order, one of whose prefixes it starts with (a prefix
# may be a whole key: "cjenik.lead" before "cjenik."). Lists, tables, switches and photos (ListSlot,
# RowsSlot, FlagSlot, ImageSlot) and the rows' texts (the announcements,
# the gym's cards, the upitnik's questions) are edited on their page only.
_TEXT_RULES = (
    ("Početna", "/", True, (
        ("Naslovnica", ("hero.", "stage.")),
        ("Ponuda", ("offer.", "landing.offer.", "landing.cta.")),
        ("Dvorana", ("gym.kicker", "gym.h2")),   # the gym training's gym.<area>.* are its own page's
        ("Galerija", ("landing.gallery.",)),
        ("Radno vrijeme i kontakt", ("info.",)),
        ("Podnožje", ("footer",)))),
    ("Raspored", "/raspored", False, (
        ("Zaglavlje i tjedan", ("raspored.head.", "raspored.week.")),
        ("Tvoj sljedeći termin", ("raspored.next.",)),
        ("Google kalendar", ("raspored.gkal.",)),              # 8.12.2026: its card under the next termin
        ("Upitnik", ("raspored.upitnik.",)),
        ("Mjesec", ("raspored.month.",)),
        ("Članarina", ("raspored.plan.", "raspored.gate.", "raspored.slots.")),
        ("Termini", ("raspored.state.", "raspored.trainer.", "raspored.termin.", "raspored.day.")),
        ("Moje rezervacije", ("raspored.mine.",)),
        ("Ponavljanje i izvještaj", ("raspored.series.", "raspored.report.")),
        ("Prozor termina", ("raspored.sheet.",)),
        ("Prozori za potvrdu", ("raspored.confirm.",)))),
    ("Karton", "/karton", False, tuple((caption, (f"karton.{area}.",)) for area, caption in KARTON_AREAS.items())),
    ("Online treninzi", "/treninzi", False, (
        ("Popis programa", ("treninzi.",)),
        ("Program", ("program.",)),
        ("Trening", ("dan.meta.", "dan.state.", "dan.go.", "dan.drop.", "dan.edit", "dan.video.", "dan.slot",
                     "dan.empty", "dan.history.")),
        ("Vježba", ("dan.exercise.",)))),
    ("Trening (izvođenje)", None, False, (
        ("Traka i zajedničko", ("player.top.", "player.finish", "player.saved", "player.optional", "player.skip",
                                "player.col.")),
        ("Vježba", ("player.step.", "player.rate.step")),
        ("Krug", ("player.round.", "player.rate.round")),
        ("Zamjena", ("player.swap.",)),
        ("Popis vježbi", ("player.list.",)),
        ("Odmor", ("player.rest.",)),
        ("Kraj treninga", ("kraj.",)),
        ("Prozor za izlazak", ("leave.",)))),
    # the gym training (26.11.2026, build 3): a member's own page, no one
    # address for staff to open (a training of theirs outside a termin is
    # one, a member's they reach as the member); since 27.11.2026 (build 2
    # of the dvoranski treninzi) under its tab, /dvoranski, which staff open
    # (their own trainings), its texts the section's first area
    ("Trening u dvorani", "/dvoranski", False, (
        ("Dvoranski treninzi", ("gym.tab.",)),
        ("Zaglavlje", ("gym.head.", "gym.state.")),
        ("Predložak", ("gym.chooser.",)),
        ("Stanica i kružni set", ("gym.add.", "gym.next", "gym.block.", "gym.whatnext")),
        ("Polja", ("gym.form.",)),
        ("Stanica", ("gym.station.", "gym.card.")),
        ("Kružni set", ("gym.circuit.",)),
        ("Pregled", ("gym.overview.",)),
        ("Kraj treninga", ("gym.done.", "gym.foot.")),
        ("Osvrt", ("gym.osvrt.",)),
        ("Prozori za potvrdu", ("gym.confirm.",)),
        ("Tablet u dvorani", ("tablet.",)))),
    ("Moja članarina", "/moja-clanarina", False, (
        ("Zaglavlje", ("clanarina.h.title",)),
        ("Planovi", ("clanarina.plan.", "clanarina.chip.", "clanarina.fact.",
                           "clanarina.pay.", "clanarina.status.", "clanarina.portal", "clanarina.switch.", "clanarina.to_card.",
                           "clanarina.lapsed.", "clanarina.none.", "clanarina.subscribe")),
        ("Računi", ("clanarina.h.bills", "clanarina.bills.")))),
    ("Cjenik", "/cjenik", True, (
        ("Zaglavlje", ("cjenik.title", "cjenik.lead", "cjenik.how", "cjenik.mine", "cjenik.featured")),
        ("Naslovi", ("cjenik.h.",)),
        ("Paketi grupnih treninga", tuple(f"cjenik.grupni{n}." for n in PAKET_LINES)),
        ("Tekstovi kartica", ("cjenik.",)),
        ("Nazivi planova", ("plan.",)),
        ("Cijene", ("price.", "addon.", "clanarina.addon.")))),
    ("Uplata na račun", "/uplata/reformer", False, (("Uplata na račun", ("uplata.",)),)),
    ("Pretplata (online)", "/pretplata/start", False, (("Pretplata", ("pretplata.",)),)),
    ("Uvjeti i ugovor", "/uvjeti-koristenja", False, (("Uvjeti korištenja", ("pravno.uvjeti.",)),
                                                      ("Ugovor o pretplati", ("pravno.ugovor.",)))),
    ("Zaštita podataka", "/privatnost", False, (("Zaštita osobnih podataka", ("pravno.privatnost.",)),)),
    ("Prehrana", "/prehrana", False, (("Prehrana", ("prehrana.",)),)),
    ("Upitnik", "/upitnik", True, (("Upitnik", ("upitnik.",)),)),
    ("Poruke treneru", "/poruke", False, (("Poruke", ("poruke.",)),)),
    ("Vodič", "/vodic", True, (("Naslov i gumb", ("vodic.title", "vodic.cta")),
                               *((f"Odjeljak {n}", (f"vodic.{n}.",)) for n in range(1, len(VODIC_SECTIONS) + 1)))),
    ("Profil", "/profil", False, (("Profil", ("profil.",)),)),
    ("Prijava i registracija", None, False, (
        ("Zajedničko", ("auth.email", "auth.password", "auth.forgot_link")),
        ("Prijava", ("auth.login.",)),
        ("Registracija", ("auth.closed", "auth.signup.")),
        ("Zaboravljena lozinka", ("auth.forgot.", "auth.back_to_login")),
        ("Nova lozinka", ("auth.reset.",)),
        ("Provjeri email", ("auth.verify.",)),
        ("Potvrdi email", ("auth.confirm.",)),
        ("Prozor prijave", ("auth.modal.",)),
        ("Prijava Googleom", ("auth.google.",)))),
    ("Aplikacija", None, False, (
        ("Vrata planova", ("app.door.",)),
        ("Poruka bez članarine", ("app.alert.",)),
        ("Instalacija", ("app.install.",)),
        ("Broj mobitela", ("app.phone.",)),
        ("Obavijesti", ("app.push.",)),
        ("Prozor za potvrdu", ("app.confirm.",)),
        ("Osvrt nakon prijave", ("app.feedback.",)),
        ("Stranica greške", ("app.error.",)),
        ("Mjesečno / Godišnje", ("period.",)))),
)


def _text_pages() -> tuple:
    """_TEXT_RULES with each plain Slot's key in its area, the areas' keys
    in registry order and an area with none left out (tests/test_copy_rule.py:
    every plain slot is in one area, none in two)."""
    place = {key: next(((page, area) for page, _, _, areas in _TEXT_RULES for area, prefixes in areas
                        if key.startswith(prefixes)), None)
             for key, slot in SLOTS.items() if type(slot) is Slot}
    pages = []
    for page, href, lists, areas in _TEXT_RULES:
        rows = tuple((area, tuple(k for k, at in place.items() if at == (page, area))) for area, _ in areas)
        pages.append((page, href, lists, tuple(r for r in rows if r[1])))
    return tuple(pages)


# (page caption, href or None, has lists of its own, ((area caption, keys), …)), the nav's order
TEXT_PAGES = _text_pages()

# The texts of card payments (Stripe: built, off): no page prints one while
# they are off, and since 30.11.2026 /tekstovi lists none then either (the
# owner: "There shouldnt be for now any mention of 'gotovina' or 'kartica'").
CARD_TEXTS = frozenset(key for key in SLOTS if key.startswith((
    "clanarina.status.renews", "clanarina.status.by_card", "clanarina.status.cancelling", "clanarina.chip.cancelling",
    "clanarina.portal", "clanarina.switch.", "clanarina.to_card.", "clanarina.subscribe", "clanarina.lapsed.hint",
    "clanarina.bills.portal")))


def text_pages(cards: bool) -> tuple:
    """TEXT_PAGES as /tekstovi lists it: whole with card payments on
    (`cards`), without CARD_TEXTS while they are off."""
    if cards:
        return TEXT_PAGES
    pages = []
    for page, href, lists, areas in TEXT_PAGES:
        rows = tuple((area, tuple(k for k in keys if k not in CARD_TEXTS)) for area, keys in areas)
        pages.append((page, href, lists, tuple(r for r in rows if r[1])))
    return tuple(pages)

# Every price the site shows -> the slot of its bazna cijena (23.11.2026;
# Croatia's Pravilnik o isticanju bazne cijene proizvoda, NN 132/2026, in
# force since 17.11.2026: beside each retail price its base price, for a
# service the one applied on 10.9.2026, or on the day it was first offered
# after that). The templates look a price's base up here (a Jinja global,
# app.py: _plan_price.html's base and base_paren) and print it under the
# price, "Bazna cijena na 10.9.2026.: 50 €"; POST /copy/{key} fills a base with its
# price's first number (app.py, copy_save). A gym card's own prices have
# theirs in its row (GYM_CARD_BASE_OF, below).
BASE_OF = {
    **{f"price.{plan}.amount": f"price.{plan}.base" for plan in REFERENCE_PRICES},
    **{f"price.{plan}.year_amount": f"price.{plan}.year_base" for plan in REFERENCE_PRICES if plan != "online"},
    "offer.online.year_price": "offer.online.year_base",
    "offer.online2.price": "offer.online2.base",
    "offer.online2.year_price": "offer.online2.year_base",
    "offer.online3.price": "offer.online3.base",
    "offer.online3.year_price": "offer.online3.year_base",
    "addon.online": "addon.online.base",
    "addon.dvorana": "addon.dvorana.base",
    **{f"cjenik.grupni{n}.price": f"cjenik.grupni{n}.base" for n in PAKET_LINES},
}
# the slots that hold a bazna cijena: each is kept as as_base has it (db.set_copy)
BASE_KEYS = frozenset(BASE_OF.values())


def base_label(price_key: str) -> str:
    """The slot of the words before a price's bazna cijena, its day among
    them: QMove's programmes were first offered on 1.12.2026 (the owner),
    so their prices name that day, and every other price the law's. The
    MojiMakrosi add-on beside online (addon.online) is no QMove price."""
    return "price.base_label_online" if price_key.startswith(("price.online.", "offer.online")) else "price.base_label"

# ---- the landing's announcements (#aktualno, in the hero) ----
# Rows of the announcements table (models.Announcement), not slots: the
# owner's cards for the month (a new group, a course), as many as he adds, up
# to db.MAX_ANNOUNCEMENTS. Each one is switched off in edit mode when it is
# over (a hidden card is not on a visitor's page at all, and with none shown
# neither is their box), may carry a photo behind it, and its link always
# leads to the contact (/#kontakt). The dicts below are keyed by the row's
# columns.

# a new card ("+ Dodaj najavu"): these placeholders to retype, shown, no photo
ANNOUNCEMENT_BLANK = {"tag": "Novo", "title": "Nova najava", "when_text": "Kada i gdje",
                      "body": "Kratki opis — klikni i upiši.", "cta": "Javi nam se"}

# the two examples the landing shipped with (the event1.* / event2.* slots'
# defaults until 18.10.2026), the cards of the demo seed (scripts/seed_demo.py);
# the migration that made them rows carries its own copy
ANNOUNCEMENT_EXAMPLES = (
    {"tag": "Novo", "title": "Treninzi za penziće", "when_text": "Utorkom i četvrtkom u 10:00",
     "body": "Lagani grupni treninzi za zlatne godine: snaga, ravnoteža i pokretljivost u ugodnom "
             "tempu, uz stručno vodstvo. Prijave u dvorani ili porukom.",
     "cta": "Javi nam se"},
    {"tag": "Nova grupa", "title": "Pilates za cure", "when_text": "Srijedom u 18:00",
     "body": "Pilates u maloj grupi: jezgra, držanje i opuštanje, za sve razine. Prijave u tijeku.",
     "cta": "Javi nam se"},
)

# A card's fields as the editor's virtual keys name them, aktualno.<id>.<field>,
# and how each is edited: a text as a Slot, its default the placeholder
# Zadano puts back (an emptied one stays empty since 20.10.2026: none is
# required); the switch as a FlagSlot, on by default; the photo as an
# ImageSlot. The label is the field's word in the editor's bar, after the
# card's number ("Najava 2: naslov", landing.html).
ANNOUNCEMENT_SLOTS: dict[str, Slot | FlagSlot | ImageSlot] = {
    "tag": Slot(ANNOUNCEMENT_BLANK["tag"], CAP, "oznaka"),
    "title": Slot(ANNOUNCEMENT_BLANK["title"], CAP, "naslov"),
    "when": Slot(ANNOUNCEMENT_BLANK["when_text"], CAP, "termin"),
    "text": Slot(ANNOUNCEMENT_BLANK["body"], CAP, "tekst"),
    "cta": Slot(ANNOUNCEMENT_BLANK["cta"], CAP, "gumb"),
    "show": FlagSlot(True, "prikazano"),
    "image": ImageSlot("slika"),
}
# where a row keeps each text ("when" is a keyword in too many places)
ANNOUNCEMENT_COLUMNS = {"tag": "tag", "title": "title", "when": "when_text", "text": "body", "cta": "cta"}

# ---- the landing's gym cards (#dvorana, under the online tiers) ----
# Rows of the gym_cards table (models.GymCard), not slots, since 20.10.2026
# (the owner: "lets add an option so that my friend can add new tabs, just
# like in the announcement part"): Dvorana, Individualno and the offers the
# gym owner adds beside them, up to db.MAX_GYM_CARDS. Each is switched off
# in edit mode when it is over (a hidden card is not on a visitor's page,
# and with none shown neither is the section). The dicts below are keyed by
# the row's columns. A card stands for plans or for none (models.GymCard);
# one he adds stands for none: his own price and the contact.

# a new card ("+ Dodaj karticu"): these placeholders to retype, shown, no
# plans, no extra lines, no base prices (the first number typed into a
# price becomes its base too, app.py: 23.11.2026)
GYM_CARD_BLANK = {"title": "Nova kartica", "lead": "Kratki opis — klikni i upiši.",
                  "points": ("Prva stavka — klikni i upiši", "Druga stavka"), "extra": (),
                  "price": "na upit", "unit": "", "year_price": "na upit", "year_unit": "",
                  "base_price": "", "base_year_price": ""}

# the two cards the landing shipped with (the offer.dvorana.* /
# offer.individualno.* slots' defaults until 20.10.2026) and the plans they
# stand for, the first pricing each: the cards of the demo seed
# (scripts/seed_demo.py); the migration that made them rows carries its own
# copy. Their own price and unit are empty: a plan prices them (and since
# 21.10.2026 their yearly price too, its price.<plan>.year_* slots: their
# own year_price / year_unit are never printed, nor their own bases since
# 23.11.2026, base_price / base_year_price: a plan's are its slots').
GYM_CARD_EXAMPLES = (
    {"title": "Dvorana", "lead": "Grupni treninzi u Dubravi.",
     "points": (f"Male grupe do {GROUP_TOKEN} polaznika", "8, 12 ili 16 treninga mjesečno", "Termin rezerviraš u aplikaciji"),
     "extra": (), "price": "", "unit": "", "year_price": "na upit", "year_unit": "", "base_price": "",
     "base_year_price": "", "plans": "grupni"},
    {"title": "Individualno", "lead": "Trener samo za tebe.",
     # their prices are the line under the card's price (landing.html,
     # .price-note), so a bullet is free text
     "points": ("Rad 1:1, po dogovoru", "U dvoje ili troje", "Kineziterapija"),
     "extra": (), "price": "", "unit": "", "year_price": "na upit", "year_unit": "", "base_price": "",
     "base_year_price": "", "plans": "individualni,poluindividualni,rehabilitacija"},
)

# A card's fields as the editor's virtual keys name them, dvorana.<id>.<field>,
# and how each is edited: a text as a Slot, its default the placeholder
# Zadano puts back (an emptied one stays empty since 20.10.2026: none is
# required); the bullets as a ListSlot (Zadano puts the new card's two
# back), and its extra lines under them as one too (20.10.2026: none until
# the editor adds one, and Zadano empties them); the switch as a FlagSlot,
# on by default. The label is the field's word in the editor's bar, after
# the card's number ("Kartica 2: naziv", landing.html). price / unit and
# year_price / year_unit print only on a card that stands for no plan: a
# plan's card prints the plan's price slots (its yearly ones since
# 21.10.2026, price.<plan>.year_amount / .year_unit). base_price /
# base_year_price (23.11.2026) are those two prices' bazna cijena, under
# them where they print (GYM_CARD_BASE_OF; the slots' BASE_OF for a plan's).
GYM_CARD_SLOTS: dict[str, Slot | ListSlot | FlagSlot] = {
    "title": Slot(GYM_CARD_BLANK["title"], CAP, "naziv"),
    "lead": Slot(GYM_CARD_BLANK["lead"], CAP, "podnaslov"),
    "points": ListSlot(GYM_CARD_BLANK["points"], CAP_ITEMS, CAP, "stavka"),
    "extra": ListSlot(GYM_CARD_BLANK["extra"], CAP_ITEMS, CAP, "dodatni tekst"),
    "price": Slot(GYM_CARD_BLANK["price"], CAP, "mjesečna cijena"),
    "unit": Slot(GYM_CARD_BLANK["unit"], CAP, "uz mjesečnu cijenu"),
    "year_price": Slot(GYM_CARD_BLANK["year_price"], CAP, "godišnja cijena"),
    "year_unit": Slot(GYM_CARD_BLANK["year_unit"], CAP, "uz godišnju cijenu"),
    "base_price": Slot(GYM_CARD_BLANK["base_price"], CAP, "bazna mjesečna cijena"),
    "base_year_price": Slot(GYM_CARD_BLANK["base_year_price"], CAP, "bazna godišnja cijena"),
    "show": FlagSlot(True, "prikazano"),
}
# where a row keeps each text (its lists, the bullets and the extra lines,
# and the switch have setters of their own: db.set_gym_card_list, each list
# in the column its field names, and db.set_gym_card_shown)
GYM_CARD_COLUMNS = {"title": "title", "lead": "lead", "price": "price", "unit": "unit",
                    "year_price": "year_price", "year_unit": "year_unit",
                    "base_price": "base_price", "base_year_price": "base_year_price"}
# a card's own price -> the column of its bazna cijena (23.11.2026), as
# BASE_OF maps a price slot to its base's
GYM_CARD_BASE_OF = {"price": "base_price", "year_price": "base_year_price"}

# ---- the price list's own services (/cjenik) ----
# Rows of the price_items table (models.PriceItem), not slots, since
# 1.12.2026: the services of the gym owner's price list that are no plan of
# the app, a card each, which he adds and deletes in edit mode, up to
# db.MAX_PRICE_ITEMS.


def price_item_label(day) -> str:
    """The words before a service's bazna cijena, naming `day`."""
    return f"Bazna cijena na {day:%-d.%-m.%Y.}"


# a new service ("+ Dodaj uslugu"): these placeholders to retype; its
# base_label is the day it is added (db.add_price_item), and the first
# number typed into its price becomes its base too (app.py)
PRICE_ITEM_BLANK = {"name": "Nova usluga", "note": "Kratki opis — klikni i upiši.", "price": "na upit", "unit": "",
                    "base_price": ""}

# A service's fields as the editor's virtual keys name them, cjenik.<id>.<field>
# (each its column's name): its default the placeholder Zadano puts back. An
# emptied one stays empty; base_label's Zadano is the law's day.
PRICE_ITEM_SLOTS = {
    "name": Slot(PRICE_ITEM_BLANK["name"], CAP, "naziv"),
    "note": Slot(PRICE_ITEM_BLANK["note"], CAP, "opis"),
    "price": Slot(PRICE_ITEM_BLANK["price"], CAP, "cijena"),
    "unit": Slot(PRICE_ITEM_BLANK["unit"], CAP, "uz cijenu"),
    "base_price": Slot(PRICE_ITEM_BLANK["base_price"], CAP, "bazna cijena"),
    "base_label": Slot("Bazna cijena na 10.9.2026.", CAP, "natpis uz baznu cijenu"),
}

# the services of his price list of 1.12.2026 (section, name, note, price,
# unit), all offered at these prices on 10.9.2026 (the owner's answer): the
# demo seed's. Production has them from migration d4b7e2c9a610, as c6e2a9b7f415
# then changed them, each with its own copy
PRICE_ITEM_EXAMPLES = (
    ("dvorana", "Tecar tretman", "", "30", "/ tretman"),
    ("dvorana", "Limfna drenaža", "", "15", "/ tretman"),
    ("dvorana", "Paket 10 tretmana leđa", "Paket za problem s leđima", "500", ""),
    ("dvorana", "Analiza posture i procjena stanja", "Polazna procjena prije programa", "60", ""),
    ("edukacija", "ABC of Fitness", "Osnove treninga", "150", ""),
    ("edukacija", "ABC of Nutrition", "Osnove prehrane", "200", ""),
    ("edukacija", "ABC of Spine", "Zdravlje leđa", "200", ""),
    ("edukacija", "E-book: Bolna leđa", "Digitalno izdanje", "29", ""),
)

# ---- the gym training's templates (27.11.2026, build 1 of
# roadmap/2026-11-27-dvoranski-treninzi-plan.md) ----
# Rows of gym_templates / gym_template_blocks (models.GymTemplate), not
# slots: the two the owner asked for ("In the start, there would be two
# templates. One is 'Stanični' with 6 'Stanica' in a row […] The second
# template is a training plan with Stanica first and then Kružni part and
# the Kružni part has 4 'Krug' parts by default"), as the code starts them:
# the dev seed's (scripts/seed_demo.py, db.reset_gym_templates) and the
# tests'; migration 9b4e2d7f1c58, which inserts them on prod, carries its own
# copy. (title, ((kind, slots, rounds, rest_seconds), …)): a Stanica none of
# the three, a Kružni set its rows, its Krug and its pause after a Krug
# (none given). Amir's own templates are build 3's.
GYM_TEMPLATES = (
    ("Stanični trening", tuple(("stanica", None, None, None) for _ in range(6))),
    ("Kružni trening", (("stanica", None, None, None), ("kruzni", 4, 4, None))),
)

# ---- the upitnik's questions (/upitnik) ----
# Rows of the upitnik_questions table (models.UpitnikQuestion), not slots,
# since 26.10.2026 (the owner: "so that Amir can also add or remove
# questions from the questionnaire"): the gym owner adds, removes, hides,
# reorders and classifies them in edit mode, up to
# db.MAX_UPITNIK_QUESTIONS; until then the fifteen were fixed in code and
# only their words were slots (upitnik.q<n>.text / .options / .low / .high,
# upitnik.q14b.text, upitnik.q15b.text). No emoji in them (the owner,
# 26.10.2026: "remove all emojis and emoticons from questions").


def _question(n: int, part: int, kind: str, text: str, options: tuple[str, ...] = (), low: str = "",
              high: str = "", scoring: str = "", role: str = "", parent: int | None = None,
              condition: str = "") -> dict:
    """One of the default questions, a row's values (its id too: the
    answers' key, q<n>; and the question it is asked after, with the
    answer that asks it, for one that is)."""
    return {"id": n, "part": part, "kind": kind, "text": text, "options": options, "low": low, "high": high,
            "scoring": scoring, "role": role, "parent_id": parent, "condition": condition}


# The gym owner's questions as the rows start, in their order: the demo
# seed's (scripts/seed_demo.py, db.add_upitnik_question) and a test's. The
# migrations that made them rows (3f8a6c2d9b71, the fifteen with ids 1–15:
# the answers stored before it keep their meaning) and the two follow-ups
# questions (5c1e7a9d2b48, which gives them the next ids, 16 and 17, on a
# database that starts from these) carry their own copies. Part 1, q1–q4
# (choices): the goal, the days a week, the minutes, the place, for the
# programme's content later, scored never. Part 2, q5–q11 (scales): the
# score, q5–q7 trening baza and q8–q11 navike. Part 3, q12–q13 (scales):
# for the trainer only. Part 4: q14 the pain question (a scale) with q16
# under it, where it hurts, asked at 4 or more, and q15 the injuries
# question (yes / no) with q17 under it, a short note, asked at yes.
UPITNIK_DEFAULT_QUESTIONS = (
    _question(1, 1, "choice", "Koji je tvoj glavni cilj?",
              ("Gubitak težine", "Povećanje snage i mišićne mase", "Bolja kondicija i izdržljivost",
               "Rehabilitacija / rješavanje bolova", "Opće zdravlje i kretanje")),
    _question(2, 1, "choice", "Koliko dana tjedno možeš trenirati?", ("2", "3", "4", "5+")),
    _question(3, 1, "choice", "Koliko minuta imaš za jedan trening?", ("do 30", "30-45", "45-60", "60+")),
    _question(4, 1, "choice", "Gdje ćeš trenirati?",
              ("Kod kuće bez opreme", "Kod kuće s osnovnom opremom", "U teretani")),
    _question(5, 2, "scale", "Koliko redovito si trenirao/la u zadnjih 6 mjeseci (2x tjedno ili više)?",
              low="uopće nisam", high="stalno i dosljedno", scoring="baza"),
    _question(6, 2, "scale", "Kako bi ocijenio/la svoju fizičku kondiciju?",
              low="vrlo loša", high="izvrsna", scoring="baza"),
    _question(7, 2, "scale", "Kako ocjenjuješ svoje poznavanje treninga?",
              low="ne znam ništa", high="znam sve i izvodim ispravno", scoring="baza"),
    _question(8, 2, "scale", "Paziš li redovito na prehranu?", low="uopće ne", high="uvijek", scoring="navike"),
    _question(9, 2, "scale", "Vodiš li aktivan životni stil izvan treninga (šetnje, kretanje)?",
              low="sjedim cijeli dan", high="stalno sam u pokretu", scoring="navike"),
    _question(10, 2, "scale", "Koliko si motiviran/a za promjenu i dosljednost?",
              low="uopće nisam", high="jako sam motiviran/a", scoring="navike"),
    _question(11, 2, "scale", "Koliko prosječno spavaš po noći?", low="manje od 4h", high="više od 8h",
              scoring="navike"),
    _question(12, 3, "scale", "Koristiš li dodatke prehrani (vitamini, minerali, kreatin...)?",
              low="nikad", high="redovito"),
    _question(13, 3, "scale", "Koliko ti je važna osobna briga o zdravlju i tijelu?",
              low="nije mi prioritet", high="izuzetno važno"),
    _question(14, 4, "scale", "Imaš li često bolove (leđa, vrat, kuk...)?", low="nikad", high="vrlo često",
              role="pain"),
    _question(16, 4, "text", "Gdje te boli?", parent=14, condition=">=4"),
    _question(15, 4, "yesno", "Imaš li ozljede, operacije ili zdravstvena ograničenja koja trebamo znati?",
              role="injuries"),
    _question(17, 4, "text", "Opiši ukratko.", parent=15, condition="yes"),
)

# a new question ("+ Dodaj pitanje"): a scale in part 2 that scores
# nothing, shown, asked always, after the last, with these placeholders to
# retype; its options are ready for the day it becomes a choice (a choice
# keeps two at least). A scale's ends print as "1 = …" and "10 = …".
UPITNIK_BLANK = {"part": 2, "kind": "scale", "text": "Novo pitanje", "options": ("Prvi odgovor", "Drugi odgovor"),
                 "low": "…", "high": "…", "scoring": "", "role": ""}

# A question's texts as the editor's virtual keys name them,
# upitnik.<id>.<field>, and how each is edited: a text as a Slot, its
# default the placeholder Zadano puts back (an emptied one stays empty: none
# is required), the options as a ListSlot (a choice's, and a multi's; app.py
# keeps two at least, upitnik.MIN_OPTIONS, and Zadano puts the placeholders
# back). The label is the field's word in the editor's bar, after the
# question's number ("Pitanje 7: tekst", "Pitanje 7: odgovor 2"). Its
# settings (part, kind, scoring, role, shown, the question it is asked
# after and the answer: parent_id, condition) are no texts: POST
# /upitnik/pitanje/{id} (qmt.upitnik.settings, qmt.upitnik.condition).
# A role's follow-up text was one of them until 27.10.2026 (followup_text):
# the follow-ups are questions of their own since.
UPITNIK_QUESTION_SLOTS: dict[str, Slot | ListSlot] = {
    "text": Slot(UPITNIK_BLANK["text"], CAP, "tekst"),
    "options": ListSlot(UPITNIK_BLANK["options"], CAP_ITEMS, CAP, "odgovor"),
    "low": Slot(UPITNIK_BLANK["low"], CAP, "uz 1"),
    "high": Slot(UPITNIK_BLANK["high"], CAP, "uz 10"),
}
# where a row keeps each text (its options have a setter of their own:
# db.set_upitnik_question_options)
UPITNIK_QUESTION_COLUMNS = {"text": "text", "low": "low", "high": "high"}


def clean(text: str) -> str:
    """What gets stored. Line breaks are kept (they print: span.t in
    base.html). Within a line every run of spaces and tabs becomes one space
    and the line is trimmed; blank lines at the start and the end go, and
    three or more line breaks in a row become two (one empty line at most).
    An empty result is an emptied text (POST /copy/{key}): stored as "",
    except a required slot's (a number), whose default comes back; a list
    item is removed; a row's cell stays empty (RowsSlot)."""
    lines = (" ".join(line.split()) for line in text.splitlines())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines).strip("\n"))


def load_items(raw: str | None, slot: ListSlot) -> list[str]:
    """A list slot's items: the stored JSON array, or the default list when
    nothing is stored (or the row cannot be read as a list)."""
    if raw is None:
        return list(slot.default)
    try:
        data = json.loads(raw)
    except ValueError:
        return list(slot.default)
    if not isinstance(data, list):
        return list(slot.default)
    return [t for t in (clean(str(x)) for x in data) if t]


def dump_items(items: list[str]) -> str:
    """What a list slot stores: a JSON array of cleaned, non-empty items."""
    return json.dumps([t for t in (clean(x) for x in items) if t], ensure_ascii=False)


def items_for(key: str, texts: dict[str, str]) -> list[str]:
    """The items a page prints for list slot `key`, given the edited texts
    (db.copy_texts()). Templates call it as copy_items (see _copy.html)."""
    return load_items(texts.get(key), SLOTS[key])


def load_rows(raw: str | None, slot: RowsSlot) -> list[list[str]]:
    """A rows slot's rows, each [first, second], cleaned: the stored JSON
    array of two-item arrays, or the default rows when nothing is stored
    (or the row cannot be read as such an array). A cell may be empty; a
    row whose two cells are both empty is dropped."""
    default = [list(row) for row in slot.default]
    if raw is None:
        return default
    try:
        data = json.loads(raw)
    except ValueError:
        return default
    if not isinstance(data, list) or not all(isinstance(row, list) and len(row) == 2 for row in data):
        return default
    rows = [[clean(str(a)), clean(str(b))] for a, b in data]
    return [row for row in rows if any(row)]


def dump_rows(rows) -> str:
    """What a rows slot stores: a JSON array of [first, second] pairs of
    cleaned texts, a row whose two cells are both empty dropped."""
    cleaned = [[clean(a), clean(b)] for a, b in rows]
    return json.dumps([row for row in cleaned if any(row)], ensure_ascii=False)


def rows_for(key: str, texts: dict[str, str]) -> list[list[str]]:
    """The rows a page prints for rows slot `key`, given the edited texts
    (db.copy_texts()). Templates call it as copy_rows (see _copy.html)."""
    return load_rows(texts.get(key), SLOTS[key])


def online_tier_names(texts: dict[str, str]) -> dict[str, str]:
    """Each online tier (models.ONLINE_TIERS) -> its name, given the edited
    texts (db.copy_texts()): its QMove card's title slot as the gym owner
    typed it, else the default ("QMove START"), as c.t prints it."""
    # an emptied title (stored "", since 20.10.2026) is no name for a
    # record: the default stands in on /clanarine and /moja-clanarina
    return {tier: texts.get(f"{slot}.title") or SLOTS[f"{slot}.title"].default
            for tier, slot in ONLINE_TIER_SLOTS.items()}


def flag_on(key: str, texts: dict[str, str]) -> bool:
    """Whether flag slot `key` is on, given the edited texts
    (db.copy_texts()): a stored "on" or "off", else the default (no row, or a
    row that is neither). Templates call it as copy_flag."""
    stored = texts.get(key)
    if stored in ("on", "off"):
        return stored == "on"
    return SLOTS[key].default


def image_name(key: str, texts: dict[str, str]) -> str | None:
    """The stored photo's file name for image slot `key`, given the edited
    texts (db.copy_texts()), or None: no row, or a row that is empty or names
    a path rather than a file ("/", "\\" or ".." in it), which is never let
    near storage. Templates call it as copy_image."""
    name = texts.get(key)
    if not name or "/" in name or "\\" in name or ".." in name:
        return None
    return name
