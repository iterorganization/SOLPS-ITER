"""Letter tables for PDF fonts the library cannot read by itself.

pypdf decodes a font from the font's own ``/ToUnicode`` table, else from
its encoding and its embedded program.  Some fonts of this corpus have
neither, or a table that stops short: the bitmap fonts of old TeX
output, the Windows code list of slide decks (it leaves code 127, the
bullet, without a name), plot programs that draw a label as a picture.
Their codes come out of a page as control characters, or as the plain
character of the code.  Other fonts name, in their code list, a glyph
the library does not know: the library then prints the NAME as text
("/radicalvertex", "/c176"), which is no word of the document.  Three
sources of letters stand in:

- the names in the font's embedded program.  The library reads them
  only when the font has no ``/ToUnicode``; a font that has a short
  one keeps codes the program names (a symbol font of the corpus names
  its rightwards arrow, and reads an exclamation mark without it).  For
  a font whose base list is its program's (no code list of its own, or
  one without a base list) every code the document neither reads nor
  names takes the letter of the name the program gives it;
- the letter of a name in the font's code list that the library does
  not know.  The glyph list gives it (the Adobe list; a part after a
  dot is dropped there: "a.sc" is an a, "zero.taboldstyle" a 0), so
  does the list of a font named Symbol or ZapfDingbats for a name that
  is a code of that list ("/c176" is the degree sign), so does the
  table of the TeX pieces below (the letter a public list of glyph
  names gives them).  Every other name becomes a SPACE in the text: a
  glyph number ("/g1862": the programs the corpus embeds are subsets
  whose tables give private codes), a name the lists do not have, the
  name of a control character.  The glyph stays on the page; the PDF
  is not touched; no letter is invented.  The precedent is the rule
  below for a picture of zero width: a space keeps two labels apart;
- the tables of this module, per document, per font (the font's object
  number inside the document, which the file fixes), per code, for
  what the other sources do not tell.  Every entry was read from the
  printed page, or from the glyph's name in the width table of the
  font's family (the Computer Modern fonts).  The bitmap fonts of the
  slide decks of the 2002 course stand there by a rule: such a font
  names each glyph by its code (the code written with a first sign for
  the tens, A being 0, and a second sign for the rest, 0-9 then A-Z)
  and draws the character of that code.  Every glyph of every font was
  seen beside its character.  A font of symbols is left out; a code
  the page shows with another glyph is taken out of its font's table;
  the ligatures of these fonts stand in it with their letters, as do
  two arrows and two letters of three other documents, read on the
  page.

Before a page is read, the letters are given to the library as the
font's ``/ToUnicode`` table.  The library reads ONLY that table when a
font has one, so the table first carries what the font already reads
today and adds the new letters on top.  The page then reads as before,
with the letters in place of the codes, and nothing else changed.
"""

from __future__ import annotations

import re
from typing import Any, Iterator

_BULLET = "\N{BULLET}"
_MINUS = "\N{MINUS SIGN}"
_RADICAL = "\N{SQUARE ROOT}"
_BRACE_TOP = "\N{PRESENTATION FORM FOR VERTICAL LEFT CURLY BRACKET}"
_BRACE_BOTTOM = "\N{PRESENTATION FORM FOR VERTICAL RIGHT CURLY BRACKET}"
_ARROW = "\N{RIGHTWARDS ARROW}"

#: the modern TeX text table, its low part, as the bitmap fonts of one
#: note of the corpus use it (the letters were read from the page)
_TEX_TEXT_LOW = {
    0x10: "\N{LEFT DOUBLE QUOTATION MARK}",
    0x11: "\N{RIGHT DOUBLE QUOTATION MARK}",
    0x15: "\N{EN DASH}",
    0x1B: "ff", 0x1C: "fi", 0x1D: "fl", 0x1E: "ffi",
}
#: a slide deck made on Windows names no glyph for code 127; the page
#: shows the round bullet there
_WINDOWS_BULLET = {0x7F: _BULLET}
#: a picture of zero width that a plot program draws beside a label it
#: also writes as text, and a character the font could not show: the
#: page shows nothing; a space keeps the two labels apart
_NOTHING_SHOWN = {0x00: " "}

#: the pieces TeX builds a big radical and a brace from, with the letter
#: the glyph list of a reader (pdf.js) gives them; the list of the TeX
#: distribution gives them none
_TEX_PIECES = {
    "radicaltp": _RADICAL, "radicalvertex": _RADICAL, "radicalbt": _RADICAL,
    "bracehtipupleft": _BRACE_BOTTOM, "bracehtipupright": _BRACE_BOTTOM,
    "bracehtipdownleft": _BRACE_TOP, "bracehtipdownright": _BRACE_TOP,
}

#: the characters of the plain list, codes 32 to 126: what a bitmap font
#: of the slide decks of the 2002 course draws at each of its codes
_CHARACTERS = {code: chr(code) for code in range(32, 127)}


def _bitmap_font(*other_glyphs: int) -> dict[int, str]:
    """The table of a bitmap font that draws the character of its code,
    without the codes where it draws another glyph (they read as a
    space)."""
    return {code: text for code, text in _CHARACTERS.items() if code not in other_glyphs}


#: (repository, path) -> {font object number: {code: text}}
DOCUMENT_FONT_TABLES: dict[tuple[str, str], dict[int, dict[int, str]]] = {
    ("SOLPS-ITER",
     "doc/Bonnin_NME_49_102250_SOLPS-ITER_opensource.pdf"): {
        30: {0x00: "("},       # TeX_CM_Maths_Extension: the big bracket
        130: {0x00: _MINUS},   # TeX_CM_Maths_Symbols
    },
    ("SOLPS-ITER", "doc/SOLPS-ITER_Eirene_averaging.pdf"): {
        8: _TEX_TEXT_LOW,      # three sizes of one bitmap font
        10: _TEX_TEXT_LOW,
        16: _TEX_TEXT_LOW,
        17: {0x88: _BULLET},   # a one-glyph bitmap font: the bullet
    },
    ("SOLPS-ITER", "doc/SOLPS_2002_Course/Edge2d.pdf"): {
        81: _WINDOWS_BULLET,   # Helvetica
        82: _WINDOWS_BULLET,   # Times-Roman
    },
    ("SOLPS-ITER", "doc/SOLPS_2002_Course/SOLPS6_xpb_I.pdf"): {
        75: _WINDOWS_BULLET,   # Times-Roman
    },
    ("SOLPS-ITER", "doc/SOLPS_2002_Course/analysis.pdf"): {
        24: _NOTHING_SHOWN,    # ArialMT-CondensedBold: a glyph it lacks
        111: _NOTHING_SHOWN,   # six one-glyph fonts of the plots
        133: _NOTHING_SHOWN,
        162: _NOTHING_SHOWN,
        171: _NOTHING_SHOWN,
        187: _NOTHING_SHOWN,
        196: _NOTHING_SHOWN,
    },
    ("SOLPS-ITER", "doc/SOLPS_2002_Course/eirene_publ.pdf"): {
        219: _WINDOWS_BULLET,  # Helvetica
        220: _WINDOWS_BULLET,  # Times-Roman
    },
    ("SOLPS-ITER", "doc/SOLPS_2002_Course/solps5matlab.pdf"): {
        80: _WINDOWS_BULLET,   # Times-BoldItalic
        81: _WINDOWS_BULLET,   # Times-Roman
        85: _WINDOWS_BULLET,   # Times-Bold
    },
    ("SOLPS-ITER", "doc/SOLPS_2002_Course/solpsimpressions.pdf"): {
        37: _WINDOWS_BULLET,   # Times-Roman
        41: _WINDOWS_BULLET,   # Times-Bold
    },
    ("SOLPS-ITER", "doc/solps/energy_analysis.pdf"): {
        8: _NOTHING_SHOWN,     # a one-glyph font of the plot
    },
    ("SOLPS-ITER", "doc/solps/resall_D.pdf"): {
        8: _NOTHING_SHOWN,     # a one-glyph font of the plot
    },
    ("SOLPS-ITER", "modules/Eirene/Database/AMdata/h2vibr.pdf"): {
        5: {0x06: "\N{GREEK CAPITAL LETTER SIGMA}"},   # CMR12
        19: {                                      # CMSY10: its table stops short
            0x00: _MINUS,
            0x03: "\N{ASTERISK OPERATOR}",
            0x0F: _BULLET,
            0x19: "\N{ALMOST EQUAL TO}",
        },
    },
    ("SOLPS-Tutorials", "docs/files/Svorc_MSc_thesis.pdf"): {
        505: {                 # CMEX10: brackets of two sizes
            0x00: "(", 0x01: ")", 0x12: "(", 0x13: ")",
        },
    },
    # the slide decks of the 2002 course: bitmap fonts that draw the
    # character of their code.  The ligatures ff, fi, fl, ffi have codes
    # of their own in these fonts (8 to 15), different from font to
    # font: nine fonts hold them, and each of their glyphs was read;
    # the signs and the Greek of the math fonts, whose codes sit
    # outside the plain list, read as spaces.  The code of one ligature
    # has a name the library's own list knows (it would read another
    # letter): the table gives the ligature.
    ("SOLPS-ITER", "doc/SOLPS_2002_Course/Drifts_xpb.pdf"): {
        10: {**_bitmap_font(), 11: "ff", 13: "fi", 14: "ffi"},   # a roman: the text of the slides
        11: {**_bitmap_font(), 11: "ff", 12: "fi", 13: "fl", 14: "ffi"},   # a roman: the red titles
        12: _bitmap_font(),                # a bold roman
        19: _bitmap_font(),                # a typewriter
        20: _bitmap_font(),                # a bold roman
        21: _bitmap_font(),                # an italic
        22: _bitmap_font(33, 58, 59, 61, 64, 126),   # a math italic: omega, a dot, a comma, a slash, a partial sign, an arrow
        28: _bitmap_font(),                # a roman: digits and brackets
        30: _bitmap_font(),                # a math italic
        67: _bitmap_font(),                # a sans: the headings
        78: _bitmap_font(),                # a math italic
        79: _bitmap_font(64),              # a math italic: a partial sign
        80: {24: " "},                     # signs: the name of one sign is a letter of the library's list (the page shows a tilde)
        81: _bitmap_font(),                # a bold roman
        95: _bitmap_font(),                # a roman
    },
    ("SOLPS-ITER", "doc/SOLPS_2002_Course/Carre.pdf"): {
        10: {**_bitmap_font(), 12: "fi"},  # a roman: the text of the slides
        11: {**_bitmap_font(), 11: "ff", 12: "fi", 13: "fl"},   # a roman: the titles
        12: _bitmap_font(),                # a bold roman
        19: _bitmap_font(59),              # an italic: a comma where the list has a semicolon
        20: _bitmap_font(123),             # a bold roman: a dash where the list has a brace
        23: _bitmap_font(64),              # an italic: a partial sign
        24: _bitmap_font(),                # a typewriter
        33: _bitmap_font(),                # a bold roman
        34: _bitmap_font(),                # a typewriter
        39: _bitmap_font(),                # a roman
    },
    ("SOLPS-ITER", "doc/SOLPS_2002_Course/Geometries.pdf"): {
        10: _bitmap_font(),                # a roman: the text of the slides
        11: {**_bitmap_font(), 12: "fi"},  # a roman
        12: _bitmap_font(),                # a bold roman
        19: _bitmap_font(),                # a bold roman
        20: _bitmap_font(),                # a bold typewriter
        37: _bitmap_font(),                # a typewriter
        46: _bitmap_font(),                # an italic
        47: _bitmap_font(),                # a bold roman: digits
        48: {**_bitmap_font(), 11: "ff", 12: "fi", 13: "fl", 14: "ffi"},   # a roman
        57: _bitmap_font(59),              # an italic: a comma where the list has a semicolon
    },
    ("SOLPS-ITER", "doc/SOLPS_2002_Course/Coupling.pdf"): {
        10: {**_bitmap_font(), 13: "fl"},  # a bold roman
        11: _bitmap_font(),                # a roman: the titles
        12: {**_bitmap_font(), 12: "fi", 13: "fl", 14: "ffi"},   # a roman
        13: _bitmap_font(),                # a bold roman
        20: _bitmap_font(),                # a typewriter
        29: _bitmap_font(),                # a typewriter
        39: _bitmap_font(),                # an italic
    },
    ("SOLPS-ITER", "doc/SOLPS_2002_Course/SOLPS6_xpb_II.pdf"): {
        10: {**_bitmap_font(), 11: "ff", 12: "fi"},   # a roman: the text of the slides
        11: _bitmap_font(),                # a typewriter
        12: _bitmap_font(),                # a bold roman
        20: _bitmap_font(),                # a roman
    },
    ("SOLPS-ITER", "doc/CPP_2006.pdf"): {
        1131: {0x03: " "},     # Symbol: the page shows a square where the list gives a letter
    },
    ("SOLPS-ITER", "doc/Ammonia_report.pdf"): {
        115: {0x01: _ARROW},   # Wingdings 3: the rightwards arrow of a reaction
    },
    ("SOLPS-ITER", "doc/SOLPS-ITER_3.0.6_Release_Notes.pdf"): {
        73: {0x01: _ARROW},    # a font of signs of Windows: the rightwards arrow
    },
    ("SOLPS-ITER", "doc/JNM_463_480.pdf"): {
        136: {0x02: "t", 0x03: "f"},   # Calibri Bold: two numbers its program cannot name; the page shows the letters
    },
}

_SIMPLE_FONTS = ("/Type1", "/MMType1", "/TrueType", "/Type3")
_SYMBOL_LISTS = ("/Symbol", "/ZapfDingbats")


def tables_for(repo: str, rel: str) -> dict[int, dict[int, str]] | None:
    """The tables of one document, or None when it has none."""
    return DOCUMENT_FONT_TABLES.get((repo, rel))


def repair_page(page: Any, tables: dict[int, dict[int, str]] | None,
                treated: set[int] | None = None) -> int:
    """Give the page's fonts their letters, in memory.

    Every font the page uses is visited, the fonts of the forms it
    draws included.  A font is treated once (*treated* keeps the ones
    done across the pages of one document).  Its letter table is built
    in four steps, each kept by the next: what it reads as it stands
    (and the codes its code list names, the document's), the letters
    of the names its embedded program gives the other codes it does
    not read, the letters of the names of its code list the library
    does not know, and its table in *tables* (the document's).  A font
    that gains nothing keeps its own table.  Returns the number of
    fonts given a table on this page.
    """
    from pypdf.generic import NameObject
    if treated is None:
        treated = set()
    given = 0
    for reference in font_references(page.get("/Resources")):
        font = reference.get_object()
        if id(font) in treated:
            continue
        if str(font.get("/Subtype")) not in _SIMPLE_FONTS:
            continue
        info = getattr(font, "indirect_reference", None)
        table = (tables or {}).get(info.idnum) if info is not None else None
        table = table or {}
        entries = _reads_today(font)
        listed = _listed_codes(font)
        gained = False
        for code, text in _program_letters(font).items():
            if code not in entries and code not in listed:
                entries[code] = text
                gained = True
        for code, text in _listed_letters(font).items():
            if code not in entries:
                entries[code] = text
                gained = True
        if table or gained:
            font[NameObject("/ToUnicode")] = _to_unicode(entries, table)
            given += 1
        treated.add(id(font))
    return given


def font_references(
    resources: Any, _seen: set[int] | None = None
) -> Iterator[Any]:
    """The font references of a resource dictionary, and of those of
    every form it draws (the indirect object of each is its number),
    with cycle detection on recursive form XObjects."""
    if not resources:
        return
    seen = set() if _seen is None else _seen
    res_id = id(resources)
    if res_id in seen:
        return
    seen.add(res_id)
    for _, reference in (resources.get("/Font") or {}).items():
        yield reference
    for _, reference in (resources.get("/XObject") or {}).items():
        drawn = reference.get_object()
        drawn_id = id(drawn)
        if drawn_id in seen:
            continue
        if drawn.get("/Subtype") == "/Form":
            seen.add(drawn_id)
            yield from font_references(drawn.get("/Resources"), seen)


def _reads_today(font: Any) -> dict[int, str]:
    """What the library reads for each code of this font as the font
    stands: its own letter table (with the names the library read in
    the embedded program when the font had no table), then the names
    of its code list that are one letter.  A font without a code list
    has none of the second kind: the library's standard list is its
    fallback, not a reading.  A name of several letters in a code list
    is no letter: the library prints the name itself."""
    from pypdf._cmap import get_encoding
    encoding, letter_table = get_encoding(font)
    entries: dict[int, str] = {}
    for key, text in (letter_table or {}).items():
        # the library keys a font's own letter table by the character of
        # the code ("A" for 65)
        code = ord(key) if isinstance(key, str) and len(key) == 1 else key
        if (isinstance(code, int) and 0 <= code < 256
                and isinstance(text, str) and text):
            entries[code] = text
    if "/Encoding" in font and isinstance(encoding, dict):
        # the library's list for a font with one covers every code: an
        # entry equal to the code's own character is its fallback, not a
        # reading
        for code, text in encoding.items():
            if (isinstance(code, int) and code not in entries
                    and isinstance(text, str) and len(text) == 1
                    and text != chr(code)):
                entries[code] = text
    return entries


_TYPE1 = ("/Type1", "/MMType1")


def _listed_names(font: Any) -> dict[int, str]:
    """The names the font's code list gives one by one (its
    ``/Differences``): the code and the name, for codes below 256."""
    encoding = font.get("/Encoding")
    encoding = encoding.get_object() if encoding is not None else None
    if not hasattr(encoding, "get") or "/Differences" not in encoding:
        return {}
    names: dict[int, str] = {}
    code: int | None = None
    for item in encoding["/Differences"]:
        if isinstance(item, int):
            code = int(item)
        elif code is not None and code < 256:
            names[code] = str(item)
            code += 1
    return names


def _listed_codes(font: Any) -> set[int]:
    """The codes the font's code list names one by one: the document's,
    whatever letter they read."""
    return set(_listed_names(font))


def _program_letters(font: Any) -> dict[int, str]:
    """The letters of the names the font's embedded program gives its
    codes, for a font whose base list is that of its program: a Type 1
    font with no code list of its own, or with one that names no base
    list.  Nothing for the other fonts, and for a name the letter list
    (the Adobe Glyph List) does not know."""
    if str(font.get("/Subtype")) not in _TYPE1:
        return {}
    encoding = font.get("/Encoding")
    encoding = encoding.get_object() if encoding is not None else None
    if encoding is not None and (not hasattr(encoding, "get") or "/BaseEncoding" in encoding):
        return {}
    descriptor = font.get("/FontDescriptor")
    descriptor = descriptor.get_object() if descriptor is not None else None
    if descriptor is None:
        return {}
    data: bytes | None = None
    compact = False
    if "/FontFile3" in descriptor:
        stream = descriptor["/FontFile3"].get_object()
        if str(stream.get("/Subtype")) in ("/Type1C", "/CFF"):
            data, compact = stream.get_data(), True
    elif "/FontFile" in descriptor:
        data = descriptor["/FontFile"].get_object().get_data()
    if not data:
        return {}
    try:
        names = _compact_names(data) if compact else _plain_names(data)
    except Exception:  # noqa: BLE001  (a program the reader cannot parse gives nothing)
        return {}
    return {code: text for code, name in names.items() if (text := _letter_of(name))}


def _plain_names(program: bytes) -> dict[int, str]:
    """The code list of a Type 1 program in the clear: the name each
    line of its encoding array gives a code."""
    clear = program.split(b"eexec", 1)[0]
    names: dict[int, str] = {}
    for match in re.finditer(rb"dup\s+(\d+)\s+/([^\s/\[\]]+)\s+put", clear):
        code = int(match.group(1))
        if code < 256:
            names[code] = match.group(2).decode("latin-1")
    return names


def _compact_names(program: bytes) -> dict[int, str]:
    """The code list of a compact font program (Type 1C): the name it
    gives each code, when the list is its own and not a standard one."""
    from io import BytesIO
    from fontTools.cffLib import CFFFontSet
    cff = CFFFontSet()
    cff.decompile(BytesIO(program), None)
    encoding = cff.topDictIndex[0].Encoding
    if not isinstance(encoding, list):
        return {}
    return {code: name for code, name in enumerate(encoding[:256])
            if name and name != ".notdef"}


def _letter_of(name: str) -> str:
    """The letters of a glyph name in the Adobe Glyph List (fontTools
    carries it); empty when the list does not know the name."""
    from fontTools.agl import toUnicode
    try:
        return toUnicode(name) or ""
    except Exception:  # noqa: BLE001
        return ""


def _symbol_list(font: Any) -> str | None:
    """The list of signs a font follows by its name: a font named Symbol
    or ZapfDingbats (the tag of a subset dropped), whether or not its
    code list says so, or one whose code list names that list as its
    base; None for the other fonts."""
    encoding = font.get("/Encoding")
    encoding = encoding.get_object() if encoding is not None else None
    if hasattr(encoding, "get") and "/BaseEncoding" in encoding:
        named = str(encoding["/BaseEncoding"])
    else:
        named = re.sub(r"^/[A-Z]{6}\+", "/", str(font.get("/BaseFont", "")))
    return named if named in _SYMBOL_LISTS else None


def _listed_letters(font: Any) -> dict[int, str]:
    """The letter of each name the font's code list gives a code and the
    library does not know (it prints the name as text).  A code the
    font already reads keeps its letter.  The names come with their
    slash, as the library's list keys do; the letter is asked of the
    name without it."""
    from pypdf._codecs import adobe_glyphs
    letters: dict[int, str] = {}
    for code, name in _listed_names(font).items():
        if name not in adobe_glyphs:
            letters[code] = _letter_of_name(name[1:] if name.startswith("/") else name, font)
    return letters


def _letter_of_name(name: str, font: Any) -> str:
    """The letter of a name the library does not know: the glyph list's
    (every sign of it prints), else the letter of the list of signs for
    a name that is a code of that list, else the letter of the table of
    the TeX pieces; a space for every other name."""
    text = _letter_of(name)
    if text and all(sign.isprintable() or sign == " " for sign in text):
        return text
    if re.fullmatch(r"c\d{2,3}", name):
        list_of_signs = _symbol_list(font)
        if list_of_signs is not None:
            from pypdf._codecs import charset_encoding
            number = int(name[1:])
            if number < len(charset_encoding[list_of_signs]):
                return charset_encoding[list_of_signs][number]
    if name in _TEX_PIECES:
        return _TEX_PIECES[name]
    return " "


def _to_unicode(entries: dict[int, str],
                table: dict[int, str]) -> Any:
    """A ``/ToUnicode`` stream: the entries the font already reads,
    then the table (a code named twice reads the table)."""
    merged = dict(entries)
    merged.update(table)
    rows = [f"<{code:02X}> <{''.join(f'{ord(char):04X}' for char in text)}>"
            for code, text in sorted(merged.items())
            if 0 <= code < 256]
    blocks = []
    for start in range(0, len(rows), 100):
        part = rows[start:start + 100]
        blocks.append(f"{len(part)} beginbfchar\n" + "\n".join(part)
                      + "\nendbfchar")
    data = ("/CIDInit /ProcSet findresource begin\n"
            "12 dict begin\nbegincmap\n"
            "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) "
            "/Supplement 0 >> def\n"
            "/CMapName /Adobe-Identity-UCS def\n"
            "/CMapType 2 def\n"
            "1 begincodespacerange\n<00> <FF>\nendcodespacerange\n"
            + "\n".join(blocks)
            + "\nendcmap\nCMapName currentdict /CMap defineresource pop\n"
            "end\nend\n").encode("ascii")
    from pypdf.generic import DecodedStreamObject
    stream = DecodedStreamObject()
    stream.set_data(data)
    return stream
