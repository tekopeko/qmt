"""The designer's folder (15.12.2026). The owner: "Lets again prepare files
for the designer who uses the codex app so that she can reorganize the
app, change colors, fonts, styling, the qmt logo without the text etc
etc."

    sh scripts/dizajn/kopija.sh <box ip>      # production's content, demo people only
    python scripts/dizajn/mapa.py [--zip]     # writes data/dizajn/mapa/qmt-dizajn/ (--baza qmt: the dev seed)

The first two rounds' bundle (build.py: one html with every page inside,
the template, a brief) let her change the look only: the pages' HTML was
generated data in that file, and her brief forbade touching it. This round
she works in the Codex app, which reads AGENTS.md from the folder it opens,
and may change the pages' structure too (the order of blocks, the
navigation, new elements) and the logo. So the bundle is a folder of plain
files, every page one she and Codex can edit:

- stranice/<grupa>/<stranica>.html: every page of build.py's list, as the
  app renders it (build.py's capture: the same accounts, the same pages),
  standalone. The app's markup stays byte for byte (its links, form
  actions, ids, classes and data attributes: the developer diffs her files
  against these), but for what a file needs to stand on its own: the
  preview's first script at the head's top and its last two at the body's
  end, the design layer (<style id="dizajn">) a link to the template, a
  <style> or <script> block two or more pages share a file in zajednicko/
  at the place it stood, the images files, the icon links pointed at logo/,
  the manifest dropped, document links dead (as build.py's).
- qmt-predlozak.css: build.py's template (base.html's token blocks, the
  fonts and radii, the design layer as it is), under this round's header
  (mapa_glava.css), its section 5 a pointer to PROMJENE.md.
- logo/: the app's logo as every page shows it (logo.png, and a copy under
  its own name, so she can replace logo.png), the mark without the text
  (scripts/dizajn/logo/, "the qmt logo without the text"), the app's icons.
- pregled.html: the viewer (mapa_pregled.html), each page in a frame read
  from its file. The pages find their own way (mapa_poslije.js), so a page
  also works opened alone, in a tab or in Codex's browser.
- zajednicko/ and izvorno/: generated, not hers: the shared blocks, the
  page map and the preview's scripts; the starting state (the template, the
  pages and the logo as built), which the viewer's "Izvorno" shows beside
  hers.
- AGENTS.md (UPUTE-ZA-CODEX.md) and PROMJENE.md (mapa_promjene.md), as they
  are.

What comes back is the folder: the developer diffs it against the folder as
built (izvorno/ is that state, and a build of the same copy gives the same
files) and rebuilds her changes in the app's templates; the template goes in
as build.py's did (the qmt-design skill, "The designer's bundle").

Local only, as build.py (whose guard, list, capture and checks this uses):
a local database, the live keys blanked before the app is imported, every
page checked for an account number but the test one and a key's shape; one
found stops the build, and nothing is written.
"""

from __future__ import annotations

import argparse
import base64
import html as markup
import importlib.util
import json
import mimetypes
import os
import re
import shutil
import sys
import unicodedata
import zipfile
from pathlib import Path
from typing import Callable
from urllib.parse import unquote

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
STATIC = ROOT / "src" / "qmt" / "web" / "static"
OUT = ROOT / "data" / "dizajn" / "mapa"
NAME = "qmt-dizajn"
VERSION = "15.12.2026"           # the folder's; build.py's single file keeps its own
NOTES = ("/* ===== 5. BILJEŠKE =====\n"
         "   Bilješke i popis promjena su u datoteci PROMJENE.md (ista mapa). */\n")
SHARED_MIN = 400                 # a block shorter than this stays in its page (build.py's measure)
MISSING = "nema.gif"             # the one pixel every image that did not load points at

# Where an address ends up is relative to the file it is written into: a
# page in stranice/<grupa>/, its copy in izvorno/stranice/<grupa>/, a shared
# file in zajednicko/. So a page is first written with these two marks and
# resolved when each file is written (and a block two pages share is still
# the same text in both): GEN for the generated parts every copy shares
# (zajednicko/, slike/), HERS for what she edits and izvorno/ keeps its own
# copy of (the template, logo/).
GEN, HERS = "\x00gen\x00", "\x00hers\x00"


def _build():
    """build.py, under a name of its own (izbor.py's; a package called build may be installed)."""
    if "qmt_dizajn_build" not in sys.modules:
        spec = importlib.util.spec_from_file_location("qmt_dizajn_build", HERE / "build.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules["qmt_dizajn_build"] = mod
        spec.loader.exec_module(mod)
    return sys.modules["qmt_dizajn_build"]


# ---------- names ----------

def fold(text: str) -> str:
    """ASCII letters only: č ć š ž lose their marks, đ (which has no
    decomposition) becomes d."""
    text = unicodedata.normalize("NFKD", text.replace("đ", "d").replace("Đ", "D"))
    return "".join(c for c in text if not unicodedata.combining(c))


def slug(text: str) -> str:
    """A title as a file's or a folder's name: folded, lower case, every run
    of other characters one hyphen ("Raspored · mjesec (trener)" →
    raspored-mjesec-trener)."""
    return re.sub(r"[^a-z0-9]+", "-", fold(text).lower()).strip("-")


def names(groups: list[dict]) -> list[tuple[str, list[str]]]:
    """Each group's folder (its name before " · ": "Član · Filip Marić" →
    clan) and its pages' file names, without .html. Two pages of a group
    with one name, or two groups with one folder, would overwrite each other
    and leave a link nowhere to go: the build stops."""
    out, folders = [], {}
    for group in groups:
        folder = slug(group["name"].split(" · ")[0])
        if not folder or folder in folders:
            sys.exit(f"the groups {folders.get(folder)!r} and {group['name']!r} get one folder ({folder!r}); "
                     "nothing written.")
        folders[folder] = group["name"]
        files: dict[str, str] = {}
        for page in group["pages"]:
            file = slug(page["title"])
            if not file or file in files:
                sys.exit(f"{group['name']}: the pages {files.get(file)!r} and {page['title']!r} get one name "
                         f"({file!r}.html); nothing written.")
            files[file] = page["title"]
        out.append((folder, list(files)))
    return out


# ---------- the images ----------

KNOWN = {"image/jpeg": ("jpg", "jpeg"), "image/png": ("png",), "image/gif": ("gif",), "image/webp": ("webp",),
         "image/svg+xml": ("svg",), "image/avif": ("avif",)}


def image_name(address: str, kind: str) -> str:
    """slike/'s name of an image: its address's last part, the query
    dropped, an extension by its content type when it has none (or another
    type's: a big PNG build.py shrank to a JPEG)."""
    last = unquote(address.split("?")[0].split("#")[0].rstrip("/").rsplit("/", 1)[-1])
    m = re.fullmatch(r"(.+)\.([A-Za-z0-9]{2,5})", last)
    stem, ext = (m.group(1), m.group(2).lower()) if m else (last, "")
    stem = re.sub(r"[^A-Za-z0-9_-]+", "-", fold(stem)).strip("-") or "slika"
    if kind in KNOWN and ext not in KNOWN[kind]:
        ext = KNOWN[kind][0]
    elif not ext:
        ext = (mimetypes.guess_extension(kind) or ".img").lstrip(".")
    return f"{stem}.{ext}"


class Images:
    """The pages' images as files. The logo and the icons are hers, where
    she finds them (logo/, copied from the app's static/ as they are); every
    other one goes into slike/ by build.py's rules (image(): fetched, shrunk,
    the ones the local disk lacks drawn or fetched from the live site), one
    file an image, the same image one file, another one with the same name
    -2. One that did not load is the one pixel, slike/nema.gif."""

    def __init__(self, source: Callable[[str, str], tuple[str, bytes] | None]):
        self.source = source
        self.by_address: dict[str, str] = {}
        self.files: dict[str, bytes] = {}
        self.missing: list[str] = []

    def target(self, group: str, address: str) -> str:
        """Where an image's address points in the folder, with its mark."""
        address = markup.unescape(address)
        bare = address.split("?")[0].split("#")[0]
        last = bare.rsplit("/", 1)[-1]
        if bare == "/static/logo.png":
            return HERS + "logo/logo.png"
        if bare.startswith("/static/icons/") and (STATIC / "icons" / last).is_file():
            return HERS + "logo/ikone/" + last
        if address not in self.by_address:
            self.by_address[address] = self._file(group, address)
        return GEN + "slike/" + self.by_address[address]

    def _file(self, group: str, address: str) -> str:
        got = self.source(group, address)
        if got is None:
            self.missing.append(address)
            self.files[MISSING] = base64.b64decode(_build().PIXEL.split(",", 1)[1])
            return MISSING
        kind, body = got
        name = first = image_name(address, kind)
        stem, ext = first.rsplit(".", 1)
        n = 1
        while name == MISSING or (name in self.files and self.files[name] != body):
            n += 1
            name = f"{stem}-{n}.{ext}"
        self.files[name] = body
        return name


# ---------- a page ----------

LAYER = re.compile(r'<style id="dizajn">.*?</style>', re.S)
ICON = re.compile(r'<link rel="(icon|apple-touch-icon)"[^>]*>')
MANIFEST = re.compile(r'\s*<link rel="manifest"[^>]*>')
SRCSET = re.compile(r'\ssrcset="[^"]*"')
# (a data-src, the payment code's address the page's script fills, is a data
# attribute: the app's markup, left as it is)
SRC = re.compile(r'(?<![\w-])(src|poster)="(/(?:static|media|slika|uplata)/[^"]+)"')
CSS_URL = re.compile(r"url\((['\"]?)(/(?:static|media|slika|uplata)/[^'\")]+)\1\)")
DOCUMENT = re.compile(r'href="/media/[^"]+"')
HEAD = re.compile(r"<head\b[^>]*>", re.I)
CHARSET = re.compile(rb"<meta charset=", re.I)
TYPE = re.compile(r"""(?<![\w-])type\s*=\s*(["']?)([^"'\s>]*)\1""", re.I)
SRC_ATTR = re.compile(r"(?<![\w-])src\s*=", re.I)
NONCE = re.compile(r"""\s+nonce(?:\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+))?""", re.I)
TIMING = re.compile(r"""\s+(?:async|defer)(?:\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+))?""", re.I)


def prepared(html: str, where: str, target: Callable[[str], str]) -> str:
    """A page as the folder keeps it, its addresses still marked: checked
    (build.py's: an account number but the test one, a key), the design
    layer the template's link where it stood (base.html's last head style:
    the template's section 4 is that layer, so a rule she takes out is out
    of the page too, as in build.py's preview), the icon links pointed at
    logo/, the manifest out, the images files (target), document links dead."""
    _build().check_page(html, where)
    if "\x00" in html:
        sys.exit(f"{where}: the page holds a NUL character (the builder's mark); nothing written.")
    layers = len(LAYER.findall(html))
    if layers != 1:
        sys.exit(f'{where}: {layers} design layers (<style id="dizajn">, base.html\'s), not one; nothing written.')
    html = LAYER.sub(lambda m: f'<link rel="stylesheet" id="qmt-predlozak" href="{HERS}qmt-predlozak.css">', html)
    html = MANIFEST.sub("", html)
    html = ICON.sub(lambda m: re.sub(r'\shref="[^"]*"', lambda h: f' href="{HERS}logo/'
                                     + ("logo.png" if m.group(1) == "icon" else "ikone/apple-touch-icon.png") + '"',
                                     m.group(0)), html)
    html = SRCSET.sub("", html)
    html = SRC.sub(lambda m: f'{m.group(1)}="{target(m.group(2))}"', html)
    html = CSS_URL.sub(lambda m: f"url({m.group(1)}{target(m.group(2))}{m.group(1)})", html)
    return DOCUMENT.sub('href="#" data-dokument', html)


def candidate(kind: str, attrs: str, text: str) -> bool:
    """A block a file may hold: inline, long enough, a style or a classic
    script (a data block, application/json and the like, stays in its
    page). One naming her template or logo stays too (a page in izvorno/
    points at izvorno/'s own copies, a file in zajednicko/ could not), and a
    script naming any of the folder's files (an address in a script is the
    page's, and the copy in izvorno/ sits a folder deeper)."""
    if len(text) < SHARED_MIN or SRC_ATTR.search(attrs) or HERS in text:
        return False
    if kind == "script":
        typed = TYPE.search(attrs)
        if typed and typed.group(2).lower() not in ("", "text/javascript"):
            return False
        return GEN not in text
    return True


def framed(html: str, where: str, path: str, folder: str, file: str) -> str:
    """The preview's scripts: the first in the head (pregled-prije.js: the
    theme, nothing that reaches a server; its data-* say which page of the
    app this is), the last two at the body's end (the page map and
    pregled-poslije.js: the links, the forms, the viewer's messages)."""
    head = HEAD.search(html)
    if not head:
        sys.exit(f"{where}: no <head>; nothing written.")
    first = (f'<script src="{GEN}zajednicko/pregled-prije.js" data-put="{markup.escape(path)}" '
             f'data-grupa="{folder}" data-stranica="{file}"></script>')
    html = html[:head.end()] + first + html[head.end():]
    last = (f'<script src="{GEN}zajednicko/stranice.js"></script>'
            f'<script src="{GEN}zajednicko/pregled-poslije.js"></script>')
    at = html.lower().rfind("</body>")
    return html + last if at < 0 else html[:at] + last + html[at:]


def resolved(text: str, gen: str, hers: str) -> str:
    return text.replace(GEN, gen).replace(HERS, hers)


def page_map(groups: list[dict], folders: list[tuple[str, list[str]]]) -> str:
    """zajednicko/stranice.js: the groups and their pages, the viewer's list
    and the links' map (one line a page)."""
    out = [f"// QMT: generated by scripts/dizajn/mapa.py ({VERSION}), not to be edited: the pages of this "
           "folder, for the viewer's list and the pages' links.",
           f'window.QMT_STRANICE = {{"verzija": {json.dumps(VERSION)}, "grupe": [']
    for g, (group, (folder, files)) in enumerate(zip(groups, folders)):
        out.append(f'  {{"ime": {json.dumps(group["name"], ensure_ascii=False)}, "mapa": "{folder}", "stranice": [')
        for p, (page, file) in enumerate(zip(group["pages"], files)):
            entry = {"naslov": page["title"], "put": page["path"], "datoteka": f"{file}.html"}
            out.append("    " + json.dumps(entry, ensure_ascii=False) + ("," if p < len(files) - 1 else ""))
        out.append("  ]}" + ("," if g < len(groups) - 1 else ""))
    return "\n".join(out + ["]};"]) + "\n"


# ---------- the folder ----------

def write(out: Path, groups: list[dict], image: Callable[[str, str], tuple[str, bytes] | None]) -> dict:
    """The folder, from captured pages: `groups` as build.rendered() gives
    them ([{name, pages: [{path, title, html}]}]), `image(group's name,
    address)` an image's (content type, bytes), or None for one that did not
    load. Everything is made and checked first, so a stop writes nothing and
    leaves an older folder as it was; then the folder is replaced. What the
    summary line says comes back."""
    b = _build()
    folders = names(groups)
    images = Images(image)
    pages = []                    # (folder, file, address, where, text with its marks)
    for group, (folder, files) in zip(groups, folders):
        for page, file in zip(group["pages"], files):
            where = f"{group['name']} {page['path']}"
            text = prepared(page["html"], where, lambda address, g=group["name"]: images.target(g, address))
            pages.append((folder, file, page["path"], where, text))

    # a block of two or more pages is a file, numbered as first met (the same
    # data, the same names); one page's own stays where it is
    blocks = b.BLOCK
    seen: dict[tuple[str, str], int] = {}
    for *_, text in pages:
        for key in {(m.group(1), m.group(3)) for m in blocks.finditer(text) if candidate(*m.groups())}:
            seen[key] = seen.get(key, 0) + 1
    shared: dict[tuple[str, str], str] = {}

    def swap(m: re.Match) -> str:
        kind, attrs, text = m.groups()
        if not candidate(kind, attrs, text) or seen[(kind, text)] < 2:
            return m.group(0)
        if (kind, text) not in shared:
            shared[(kind, text)] = f"app-{len(shared) + 1:02d}.{'css' if kind == 'style' else 'js'}"
        href, rest = f"{GEN}zajednicko/{shared[(kind, text)]}", NONCE.sub("", attrs)
        if kind == "style":
            return f'<link rel="stylesheet"{rest} href="{href}">'
        # a classic external script runs where it stands, as the inline one
        # did; async or defer (meaningless inline) would move it
        return f'<script{TIMING.sub("", rest)} src="{href}"></script>'

    files: dict[str, bytes] = {}
    for folder, file, path, where, text in pages:
        text = framed(blocks.sub(swap, text), where, path, folder, file)
        for at, gen, hers in ((f"stranice/{folder}/{file}.html", "../../", "../../"),
                              (f"izvorno/stranice/{folder}/{file}.html", "../../../", "../../")):
            body = resolved(text, gen, hers).encode()
            # read from file:// a page has no header to say its encoding: the
            # browser takes the meta's, which it looks for in the first 1024 bytes
            charset = CHARSET.search(body)
            if not charset or charset.start() > 1000:
                sys.exit(f"{where}: no <meta charset> in the page's first kilobyte (a file read in the wrong "
                         "encoding garbles č ć đ š ž); nothing written.")
            files[at] = body
    for (kind, text), name in shared.items():
        count = seen[(kind, text)]
        note = (f"QMT: generated from the app's pages by scripts/dizajn/mapa.py ({VERSION}), not to be edited; "
                f"loaded by {count} pages (and their copies in izvorno/).")
        files[f"zajednicko/{name}"] = ((f"/* {note} */\n" if kind == "style" else f"// {note}\n")
                                       + resolved(text, "../", "../")).encode()
    files["zajednicko/stranice.js"] = page_map(groups, folders).encode()
    files["zajednicko/pregled-prije.js"] = (HERE / "mapa_prije.js").read_bytes()
    files["zajednicko/pregled-poslije.js"] = (HERE / "mapa_poslije.js").read_bytes()
    for name, body in images.files.items():
        files[f"slike/{name}"] = body

    head = (HERE / "mapa_glava.css").read_text(encoding="utf-8").replace("{VERSION}", VERSION)
    css = b.template(head, NOTES).encode()
    files["qmt-predlozak.css"] = files["izvorno/qmt-predlozak.css"] = css
    files["AGENTS.md"] = (HERE / "UPUTE-ZA-CODEX.md").read_bytes()
    files["PROMJENE.md"] = (HERE / "mapa_promjene.md").read_bytes()
    count = len(pages)
    viewer = ((HERE / "mapa_pregled.html").read_text(encoding="utf-8")
              .replace("{{VERSION}}", VERSION).replace("{{COUNT}}", str(count)))
    logo = (STATIC / "logo.png").read_bytes()
    files["logo/logo.png"] = files["logo/qmt-logo-s-tekstom.png"] = files["izvorno/logo/logo.png"] = logo
    for icon in sorted((STATIC / "icons").glob("*.png")):
        files[f"logo/ikone/{icon.name}"] = files[f"izvorno/logo/ikone/{icon.name}"] = icon.read_bytes()
    for mark in sorted((HERE / "logo").rglob("*")):           # the main session's: the mark without the text
        rel = mark.relative_to(HERE / "logo")
        if mark.is_file() and not any(part.startswith(".") for part in rel.parts):
            if f"logo/{rel.as_posix()}" in files:
                sys.exit(f"scripts/dizajn/logo/{rel.as_posix()} would replace the app's own logo file; "
                         "nothing written.")
            files[f"logo/{rel.as_posix()}"] = mark.read_bytes()

    # the folder is replaced, never merged: a page or an image an older build
    # left would be a file she edits for nothing
    if out.exists() and any(out.iterdir()) and not (out / "pregled.html").exists():
        sys.exit(f"{out} is not a folder this builder wrote (no pregled.html); remove it by hand.")
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    (out / "pregled.html").write_text(viewer, encoding="utf-8")       # first: the mark of a folder of ours
    for at, body in files.items():
        path = out / at
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
    return {"pages": count, "shared": len(shared), "images": len(images.files), "missing": images.missing,
            "folder": out}


def pack(folder: Path, archive: Path) -> None:
    """The folder as one zip, its folder inside (what she unpacks is the folder)."""
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                z.write(path, f"{folder.name}/{path.relative_to(folder).as_posix()}")


def main() -> None:
    b = _build()                  # first: it blanks the live keys before anything imports the app
    ap = argparse.ArgumentParser(description="The designer's folder → data/dizajn/mapa/qmt-dizajn/")
    ap.add_argument("--baza", choices=b.DATABASES, default="qmt_dizajn",
                    help="qmt_dizajn: kopija.sh's copy of production (default); qmt: the dev seed")
    ap.add_argument("--zip", action="store_true", help="also data/dizajn/mapa/qmt-dizajn.zip, the folder in one file")
    args = ap.parse_args()
    os.environ["DATABASE_URL"] = f"postgresql+psycopg:///{args.baza}"
    b.guard()
    groups = b.rendered()
    clients = {group["name"]: group["client"] for group in groups}
    folder, archive = OUT / NAME, OUT / f"{NAME}.zip"
    stats = write(folder, groups, lambda group, address: b.image(clients[group], address))
    for address in b.MISSING:
        print("an image that did not load:", address)
    archive.unlink(missing_ok=True)       # never a zip of an older folder beside this one
    if args.zip:
        pack(folder, archive)
    size = sum(p.stat().st_size for p in folder.rglob("*") if p.is_file())
    print(f"{stats['pages']} pages, {stats['shared']} shared files, {stats['images']} images, {size / 1e6:.1f} MB → "
          f"{folder}" + (f" (zip {archive.stat().st_size / 1e6:.1f} MB)" if args.zip else ""))


if __name__ == "__main__":
    main()
