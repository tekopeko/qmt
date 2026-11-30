"""A transfer to the studio's account: what it says, and its scan-to-pay code.

30.11.2026. The owner: "For now the gym memberships and all services in that
section will be paid via the account", with "a qr code for scan to pay option
in the bank apps". What Croatian bank apps scan off a payment slip is not a QR
code but the HUB-3A slip's 2D barcode (PDF417), so that is what this makes, by
the Croatian Banking Association's own specification: "Uputa o upotrebi PDF417
2D bar koda na papirnatim nalozima za plaćanje … (obrazac HUB3A)", version 6,
September 2022, euro (hub.hr, 2DBK_EUR_Uputa_1.pdf). Every number below that
says "the specification" is from it.

Pure: no database, no request. db.py keeps the account and the prices
(models.PaymentDetails), app.py shows them.
"""

from __future__ import annotations

import io
import re
import unicodedata
from decimal import Decimal
from typing import NamedTuple

# The specification's characters: the digits, the 27 letters of the Croatian
# alphabet (dž, lj and nj are two each), Q W X Y, the space and , . : - + ? ' / ( )
_LETTERS = "abcčćdđefghijklmnoprsštuvzž" + "qwxy"
ALLOWED = frozenset("0123456789 ,.:-+?'/()" + _LETTERS + _LETTERS.upper())
# what people type for one of them
_ALIKE = str.maketrans({"–": "-", "—": "-", "‑": "-", "’": "'", "‘": "'", "`": "'", "&": "i", "_": "-", ";": ","})

# The specification's field lengths, in characters (not bytes).
NAME_MAX, RECIPIENT_MAX, ADDRESS_MAX, REFERENCE_MAX, DESCRIPTION_MAX = 30, 25, 27, 22, 35
MODEL = "HR00"                   # a reference without control digits
PURPOSE = "SCVE"                 # ISO 20022: a purchase of services
# The plan's number in the reference ("28-5-10": member 28, reformer, 10). Fixed
# for good: references already on people's statements are read by it.
PLAN_NO = {"grupni": 1, "individualni": 2, "poluindividualni": 3, "rehabilitacija": 4, "reformer": 5}


def clean(text: str, longest: int) -> str:
    """`text` as the code may carry it: look-alikes as their plain character
    ("–" as "-"), another language's accents dropped ("é" as "e"), any other
    character gone, spaces single, at most `longest` characters (cut, as the
    specification says of a field that is too long). The letters of the
    Croatian alphabet stay as they are."""
    out = []
    for ch in unicodedata.normalize("NFC", text).translate(_ALIKE):
        if ch in ALLOWED:
            out.append(ch)
        elif ch.isspace():
            out.append(" ")
        else:
            out += [c for c in unicodedata.normalize("NFKD", ch) if c in ALLOWED]
    return re.sub(" +", " ", "".join(out)).strip()[:longest].rstrip()


def read_iban(text: str) -> str | None:
    """A Croatian IBAN as it is stored: "HR" and 19 digits, spaces dropped,
    its control digits right (ISO 13616: mod 97 is 1, so a mistyped digit or
    two swapped ones never pass); None for anything else."""
    iban = re.sub(r"\s+", "", text).upper()
    if not re.fullmatch(r"HR[0-9]{19}", iban):
        return None
    number = "".join(str(int(ch, 36)) for ch in iban[4:] + iban[:4])
    return iban if int(number) % 97 == 1 else None


def spaced(iban: str) -> str:
    """An IBAN as people read it, in fours: "HR12 1001 0051 8630 0016 0"."""
    return " ".join(iban[i:i + 4] for i in range(0, len(iban), 4))


def euros(amount: Decimal) -> str:
    """An amount as the pages print it: "35", "199,50" (no sign)."""
    return f"{amount:.0f}" if amount == amount.to_integral_value() else f"{amount:.2f}".replace(".", ",")


class Transfer(NamedTuple):
    """One transfer, as the window shows it and its code carries it."""

    payer: str
    recipient: str
    street: str
    place: str
    iban: str
    amount: Decimal
    reference: str               # without its model
    description: str

    def text(self) -> str:
        """The specification's 14 fields, each ended by the next one's line
        feed: the header, EUR, the amount in cents padded with zeros to 15,
        the payer (the name alone: the app holds no address of his), the
        recipient, the account, the model and the reference, the purpose and
        the description."""
        cents = int((self.amount * 100).to_integral_value())
        if not 0 < cents < 10 ** 15 or read_iban(self.iban) != self.iban:
            raise ValueError("no such transfer")
        return "\n".join((
            "HRVHUB30", "EUR", f"{cents:015d}",
            clean(self.payer, NAME_MAX), "", "",
            clean(self.recipient, RECIPIENT_MAX), clean(self.street, ADDRESS_MAX), clean(self.place, ADDRESS_MAX),
            self.iban, MODEL, clean(self.reference, REFERENCE_MAX), PURPOSE,
            clean(self.description, DESCRIPTION_MAX)))


def reference(user_id: int, plan: str, n: int) -> str:
    """The transfer's reference, which tells staff whose it is and what for:
    the member, the plan's number, how many (termini, or a paket's
    trainings)."""
    return f"{user_id}-{PLAN_NO[plan]}-{n}"


def code_rows(text: str) -> list:
    """The PDF417 symbol of `text` by the specification: UTF-8, 9 data
    columns, error correction level 4, and binary encoding (its point 5),
    neither compact nor macro. The library picks the shortest mix of modes
    by itself, with no way to ask for binary, so the data words are made
    here by its byte mode alone (901, or 924 when the bytes are a multiple
    of six, then compact_bytes) and the rest is the library's own: padding,
    error correction, rows."""
    from pdf417gen import compaction, encoding

    columns, level = 9, 4
    data = text.encode("utf-8")
    latch = compaction.BYTE_LATCH_ALT if len(data) % 6 == 0 else compaction.BYTE_LATCH
    words = [latch, *compaction.compact_bytes(data)]
    correction = 2 ** (level + 1)
    padding = encoding.get_padding(len(words), correction, columns)
    length = 1 + len(words) + len(padding)
    encoding.validate_barcode_size(length, -(-(length + correction) // columns))
    words = [length, *words, *padding]
    words += encoding.compute_error_correction_code_words(words, level)
    return list(encoding.encode_rows(list(encoding.chunks(words, columns)), columns, level))


def code_png(text: str, scale: int = 4) -> bytes:
    """The code as a PNG: black on white whatever the theme (a scanner needs
    the contrast), a module `scale` pixels wide and three times as tall
    (the specification's 3 : 1), with a wide quiet zone round it (two
    modules at least; ten here, for a camera pointed at a screen)."""
    from pdf417gen import render_image

    image = render_image(code_rows(text), scale=scale, ratio=3, padding=10 * scale).convert("1")
    out = io.BytesIO()
    image.save(out, "PNG", optimize=True)
    return out.getvalue()
