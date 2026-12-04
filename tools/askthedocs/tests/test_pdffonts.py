"""Letter tables for PDF fonts the library cannot read by itself.

The letters are given to the library as a font's letter table.  On
made-up pages: a font without any table reads ours; what a font
already reads from its code list is kept; what a font already reads
from its own letter table is kept; a font inside a form the page draws
is reached too.  The names in a font's embedded program are read beside
a short letter table, for the codes the document leaves without a
reading, and only there: a code list or a base list of the document's
wins, and the document's table wins over the program.  And on the real
corpus, when a checkout stands beside the package: the pages of the
documents of the tables that use a tabled font read without a control
character, the symbol font of the molecule table reads its arrows, and
nothing else changes but the letters the program, the name or the table
give.

The names a code list gives that the library does not know were printed
as text ("/radicalvertex", "/c176"): each reads now as its letter, from
the glyph list (a part after a dot dropped), from the list of a font
named Symbol for a code number, from the table of the TeX pieces, or as
a space.  A bitmap font of the slide decks of the 2002 course reads the
character of its code from the document's table.  And on the real
documents: no name is left as text in the thirteen documents that
printed names, and the pages read their letters.
"""

from __future__ import annotations

import io
import unicodedata
from pathlib import Path

import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.generic import (ArrayObject, DecodedStreamObject, DictionaryObject,
                           NameObject, NumberObject)

from askthedocs import extract, pdffonts

_STUDY = "\N{MINUS SIGN}"
_ARROW = "\N{RIGHTWARDS ARROW}"
_RADICAL = "\N{SQUARE ROOT}"
_BRACE_TOP = "\N{PRESENTATION FORM FOR VERTICAL LEFT CURLY BRACKET}"
_BRACE_BOTTOM = "\N{PRESENTATION FORM FOR VERTICAL RIGHT CURLY BRACKET}"

#: a Type 1 font program in the clear, its code list naming a minus
#: sign, a rightwards arrow and a Greek letter (only the clear part is
#: read)
_PROGRAM = b"""%!PS-AdobeFont-1.0: CMSY10 001.000
/FontName /CMSY10 def
/PaintType 0 def
/FontType 1 def
/FontMatrix [0.001 0 0 0.001 0 0] readonly def
/Encoding 256 array
0 1 255 {1 index exch /.notdef put} for
dup 0 /minus put
dup 33 /arrowright put
dup 65 /alpha put
readonly def
currentdict end
currentfile eexec
"""


def _shown(data: bytes) -> bytes:
    """A literal string of a content stream: every byte in octal."""
    return b"(" + b"".join(f"\\{byte:03o}".encode() for byte in data) + b")"


def _pdf(tmp_path: Path, *fonts: tuple[DictionaryObject, bytes]) -> int:
    """One page that shows each font's bytes with its font; the fonts
    are added as indirect objects.  Writes the page to tmp_path and
    returns the object number of the LAST font."""
    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=200)
    resources = {}
    commands = b""
    last = 0
    for number, (font, data) in enumerate(fonts, start=1):
        reference = writer._add_object(font)
        last = reference.idnum
        resources[f"/F{number}"] = reference
        commands += f"BT /F{number} 12 Tf 20 {180 - 20 * number} Td ".encode() + _shown(data) + b" Tj ET\n"
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject(k): v for k, v in resources.items()})})
    stream = DecodedStreamObject()
    stream.set_data(commands)
    page[NameObject("/Contents")] = writer._add_object(stream)
    target = tmp_path / "page.pdf"
    with open(target, "wb") as handle:
        writer.write(handle)
    return last


def _bitmap_font(writer: PdfWriter, code: int) -> DictionaryObject:
    """A Type 3 font of one glyph, its code named by a bare number."""
    procedure = DecodedStreamObject()
    procedure.set_data(b"1000 0 0 0 0 0 d0")
    return DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type3"),
        NameObject("/FontBBox"): ArrayObject([NumberObject(0)] * 4),
        NameObject("/FontMatrix"): ArrayObject([NumberObject(0.001), NumberObject(0),
                                                NumberObject(0), NumberObject(0.001),
                                                NumberObject(0), NumberObject(0)]),
        NameObject("/CharProcs"): DictionaryObject({NameObject(f"/a{code}"): writer._add_object(procedure)}),
        NameObject("/Encoding"): DictionaryObject({
            NameObject("/Type"): NameObject("/Encoding"),
            NameObject("/Differences"): ArrayObject([NumberObject(code), NameObject(f"/a{code}")])}),
        NameObject("/FirstChar"): NumberObject(code),
        NameObject("/LastChar"): NumberObject(code),
        NameObject("/Widths"): ArrayObject([NumberObject(1000)]),
    })


def _one_font_pdf(tmp_path: Path, make_font, data: bytes) -> int:
    """One page that shows *data* with one font, built on the page's
    writer by *make_font* (so that the program it embeds is an object
    of the same file).  Returns the font's object number."""
    writer = PdfWriter()
    reference = writer._add_object(make_font(writer))
    page = writer.add_blank_page(width=300, height=200)
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): reference})})
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 20 100 Td " + _shown(data) + b" Tj ET")
    page[NameObject("/Contents")] = writer._add_object(stream)
    target = tmp_path / "page.pdf"
    with open(target, "wb") as handle:
        writer.write(handle)
    return reference.idnum


def _embedded_font(writer: PdfWriter, table: dict[int, str] | None,
                   encoding: DictionaryObject | NameObject | None = None) -> DictionaryObject:
    """A Type 1 font that embeds ``_PROGRAM``, carries the letter table
    given, and the code list given."""
    program = DecodedStreamObject()
    program.set_data(_PROGRAM)
    descriptor = DictionaryObject({
        NameObject("/Type"): NameObject("/FontDescriptor"),
        NameObject("/FontName"): NameObject("/CMSY10"),
        NameObject("/Flags"): NumberObject(4),
        NameObject("/FontFile"): writer._add_object(program),
    })
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/CMSY10"),
        NameObject("/FirstChar"): NumberObject(0),
        NameObject("/LastChar"): NumberObject(65),
        NameObject("/FontDescriptor"): writer._add_object(descriptor),
    })
    if table:
        font[NameObject("/ToUnicode")] = _letter_table("", table)
    if encoding is not None:
        font[NameObject("/Encoding")] = encoding
    return font


def _letter_table(target: str, entries: dict[int, str]) -> DecodedStreamObject:
    rows = "".join(f"<{code:02X}> <{''.join(f'{ord(c):04X}' for c in text)}>\n"
                   for code, text in entries.items())
    stream = DecodedStreamObject()
    stream.set_data(("/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n"
                     "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n"
                     "/CMapName /Adobe-Identity-UCS def\n/CMapType 2 def\n"
                     "1 begincodespacerange\n<00> <FF>\nendcodespacerange\n"
                     f"{len(entries)} beginbfchar\n{rows}endbfchar\nendcmap\n"
                     "CMapName currentdict /CMap defineresource pop\nend\nend\n").encode())
    return stream


def _text(path: Path, tables=None) -> str:
    texts, _, _, error = extract.extract_pdf_pages(path, font_tables=tables)
    assert error is None
    return "".join(text for _, text in texts)


def test_a_font_without_any_table_reads_ours(tmp_path: Path) -> None:
    writer = PdfWriter()
    number = _pdf(tmp_path, (_bitmap_font(writer, 0x10), bytes([0x10, 0x41])))
    assert _text(tmp_path / "page.pdf") == "\x10A"
    tables = {number: {0x10: "\N{LEFT DOUBLE QUOTATION MARK}"}}
    assert _text(tmp_path / "page.pdf", tables) == "\N{LEFT DOUBLE QUOTATION MARK}A"


def test_what_the_font_reads_from_its_code_list_is_kept(tmp_path: Path) -> None:
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Times-Roman"),
        NameObject("/Encoding"): DictionaryObject({
            NameObject("/Type"): NameObject("/Encoding"),
            NameObject("/Differences"): ArrayObject([NumberObject(0x61), NameObject("/bullet")])}),
    })
    number = _pdf(tmp_path, (font, bytes([0x61, 0x00, 0x42])))
    assert _text(tmp_path / "page.pdf") == "\N{BULLET}\x00B"
    assert _text(tmp_path / "page.pdf", {number: {0x00: _STUDY}}) == "\N{BULLET}" + _STUDY + "B"


def test_what_the_font_reads_from_its_own_letter_table_is_kept(tmp_path: Path) -> None:
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Times-Roman"),
        NameObject("/ToUnicode"): _letter_table("", {0x41: "\N{GREEK SMALL LETTER ALPHA}"}),
    })
    number = _pdf(tmp_path, (font, bytes([0x41, 0x00, 0x42])))
    assert _text(tmp_path / "page.pdf") == "\N{GREEK SMALL LETTER ALPHA}\x00B"
    assert _text(tmp_path / "page.pdf", {number: {0x00: _STUDY, 0x42: "!"}}) == "\N{GREEK SMALL LETTER ALPHA}" + _STUDY + "!"


def test_a_font_inside_a_form_the_page_draws_is_reached(tmp_path: Path) -> None:
    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=200)
    reference = writer._add_object(_bitmap_font(writer, 0x10))
    form = DecodedStreamObject()
    form.set_data(b"BT /Fx 12 Tf 20 100 Td " + _shown(bytes([0x10, 0x43])) + b" Tj ET")
    form.update({
        NameObject("/Type"): NameObject("/XObject"),
        NameObject("/Subtype"): NameObject("/Form"),
        NameObject("/BBox"): ArrayObject([NumberObject(0), NumberObject(0),
                                          NumberObject(300), NumberObject(200)]),
        NameObject("/Resources"): DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/Fx"): reference})}),
    })
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/XObject"): DictionaryObject({NameObject("/Fm1"): writer._add_object(form)})})
    contents = DecodedStreamObject()
    contents.set_data(b"/Fm1 Do")
    page[NameObject("/Contents")] = writer._add_object(contents)
    target = tmp_path / "form.pdf"
    with open(target, "wb") as handle:
        writer.write(handle)
    assert _text(target) == "\x10C"
    assert _text(target, {reference.idnum: {0x10: _STUDY}}) == _STUDY + "C"


def test_the_names_in_the_embedded_program_are_read_beside_a_letter_table(
        tmp_path: Path) -> None:
    """The library reads a program's names only when the font has no
    letter table.  A font with a short one keeps the codes the program
    names: here the arrow and the minus sign."""
    def make(writer: PdfWriter) -> DictionaryObject:
        return _embedded_font(writer, {0x41: "\N{GREEK SMALL LETTER ALPHA}"})
    _one_font_pdf(tmp_path, make, bytes([0x21, 0x00, 0x41]))
    assert _text(tmp_path / "page.pdf") == _ARROW + _STUDY + "\N{GREEK SMALL LETTER ALPHA}"


def test_the_program_gives_only_what_the_document_leaves_without(tmp_path: Path) -> None:
    """A code list of the document's wins for the codes it names; the
    program's names fill the rest only while the program's list is the
    base.  A base list the document names puts the program's out."""
    listed = DictionaryObject({
        NameObject("/Type"): NameObject("/Encoding"),
        NameObject("/Differences"): ArrayObject([NumberObject(0x21), NameObject("/bullet")]),
    })
    _one_font_pdf(tmp_path, lambda writer: _embedded_font(writer, {0x41: "A"}, listed),
                  bytes([0x21, 0x00, 0x41]))
    assert _text(tmp_path / "page.pdf") == "\N{BULLET}" + _STUDY + "A"
    _one_font_pdf(tmp_path, lambda writer: _embedded_font(writer, {0x21: "!"}, NameObject("/WinAnsiEncoding")),
                  bytes([0x21, 0x00, 0x41]))
    assert _text(tmp_path / "page.pdf") == "!\x00A"
    # a code the list names keeps the document's letter, though it be
    # the code's own character and the program names it otherwise
    named = DictionaryObject({
        NameObject("/Type"): NameObject("/Encoding"),
        NameObject("/Differences"): ArrayObject([NumberObject(0x41), NameObject("/A")]),
    })
    _one_font_pdf(tmp_path, lambda writer: _embedded_font(writer, {0x21: "!"}, named),
                  bytes([0x21, 0x41]))
    assert _text(tmp_path / "page.pdf") == "!A"


def test_the_document_s_table_wins_over_the_program(tmp_path: Path) -> None:
    number = _one_font_pdf(tmp_path, lambda writer: _embedded_font(writer, None), bytes([0x21, 0x00]))
    assert _text(tmp_path / "page.pdf", {number: {0x21: "X"}}) == "X" + _STUDY


def test_the_tables_are_shaped_and_named() -> None:
    assert pdffonts.tables_for("SOLPS-ITER", "doc/no-such.pdf") is None
    for (repo, rel), fonts in pdffonts.DOCUMENT_FONT_TABLES.items():
        assert repo in ("SOLPS-ITER", "SOLPS-Tutorials") and rel.endswith(".pdf")
        assert fonts, (repo, rel)
        for number, table in fonts.items():
            assert isinstance(number, int) and number > 0
            assert table, (repo, rel, number)
            for code, text in table.items():
                assert 0 <= code < 256 and isinstance(text, str) and text.strip() or text == " "
    assert len(pdffonts.DOCUMENT_FONT_TABLES) == 21


_LISTED = 0x18      # a byte the document's own encoding leaves undefined: the library reads it through the font


def _named_font(base: str, names: list, subtype: str = "/Type1",
                table: dict[int, str] | None = None) -> DictionaryObject:
    """A simple font whose code list names the codes one by one, with
    the letter table given (none by default)."""
    differences: list = []
    for code, name in names:
        differences += [NumberObject(code), NameObject(name)]
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject(subtype),
        NameObject("/BaseFont"): NameObject(base),
        NameObject("/FirstChar"): NumberObject(0),
        NameObject("/LastChar"): NumberObject(255),
        NameObject("/Encoding"): DictionaryObject({
            NameObject("/Type"): NameObject("/Encoding"),
            NameObject("/Differences"): ArrayObject(differences)}),
    })
    if table:
        font[NameObject("/ToUnicode")] = _letter_table("", table)
    return font


def _read(tmp_path: Path, font: DictionaryObject, data: bytes, tables=None) -> str:
    _pdf(tmp_path, (font, data))
    return _text(tmp_path / "page.pdf", tables)


def test_a_name_with_a_part_after_a_dot_is_the_letter_of_its_first_part(tmp_path: Path) -> None:
    font = _named_font("/HKEYCO+TeXGyreHeros-Regular",
                       [(_LISTED, "/a.sc"), (_LISTED + 1, "/zero.taboldstyle")])
    assert _read(tmp_path, font, bytes([_LISTED, _LISTED + 1, 0x41])) == "a0A"


def test_a_uni_name_is_its_character_when_it_prints_and_a_space_otherwise(tmp_path: Path) -> None:
    font = _named_font("/HUECVP+TT15Et00",
                       [(_LISTED, "/uni00E9"), (_LISTED + 1, "/uni0009")], subtype="/TrueType")
    assert _read(tmp_path, font, bytes([_LISTED, _LISTED + 1, 0x41])) == "é A"


def test_a_code_number_reads_the_sign_of_the_list_of_a_font_named_symbol(tmp_path: Path) -> None:
    font = _named_font("/FKGIAN+Symbol",
                       [(_LISTED, "/c176"), (_LISTED + 1, "/c111"), (_LISTED + 2, "/c240")])
    number = _pdf(tmp_path, (font, bytes([_LISTED, _LISTED + 1, _LISTED + 2, 0x41])))
    assert _text(tmp_path / "page.pdf") == "°οðA"
    # the document's table has the last word: a sign the page does not show is a space
    assert _text(tmp_path / "page.pdf", {number: {_LISTED + 2: " "}}) == "°ο A"


def test_a_code_number_of_a_font_of_another_name_is_a_space(tmp_path: Path) -> None:
    font = _named_font("/GEMFBE+WPMathA", [(_LISTED, "/c50"), (_LISTED + 1, "/c43")])
    assert _read(tmp_path, font, bytes([_LISTED, _LISTED + 1, 0x41])) == "  A"


def test_a_tex_piece_reads_the_letter_of_the_public_list(tmp_path: Path) -> None:
    font = _named_font("/FNINDL+CMEX10",
                       [(_LISTED, "/radicalvertex"), (_LISTED + 1, "/bracehtipupleft"),
                        (_LISTED + 2, "/bracehtipdownright")])
    assert _read(tmp_path, font, bytes([_LISTED, _LISTED, _LISTED + 1, _LISTED + 2, 0x41])) == "√√" + _BRACE_BOTTOM + _BRACE_TOP + "A"


def test_a_glyph_number_is_a_space(tmp_path: Path) -> None:
    """The programs the corpus embeds are subsets whose tables give
    private codes: a glyph number names nothing the document carries."""
    font = _named_font("/MLNEJG+Calibri-Bold", [(_LISTED, "/g415"), (_LISTED + 1, "/g414")])
    assert _read(tmp_path, font, bytes([_LISTED, _LISTED, _LISTED + 1, 0x41])) == "   A"


def test_a_name_of_no_kind_is_a_space(tmp_path: Path) -> None:
    font = _named_font("/CCHDOA+MSTT31c51900", [(_LISTED, "/G26"), (_LISTED + 1, "/C18")])
    assert _read(tmp_path, font, bytes([_LISTED, _LISTED, _LISTED + 1, 0x41])) == "   A"


def test_a_name_the_library_knows_keeps_its_letter(tmp_path: Path) -> None:
    font = _named_font("/Times-Roman", [(_LISTED, "/bullet"), (_LISTED + 1, "/G26")])
    assert _read(tmp_path, font, bytes([_LISTED, _LISTED + 1, 0x41])) == "\N{BULLET} A"


def test_what_the_font_reads_from_its_own_table_keeps_its_letter_over_the_name(tmp_path: Path) -> None:
    font = _named_font("/Times-Roman", [(_LISTED, "/G26")], table={_LISTED: "X"})
    assert _read(tmp_path, font, bytes([_LISTED, 0x41])) == "XA"


def _bitmap_font_by_code(writer: PdfWriter, names: list) -> DictionaryObject:
    """A bitmap font of Type 3 that names each glyph by its code, as
    the slide decks of the 2002 course do."""
    procedure = DecodedStreamObject()
    procedure.set_data(b"1000 0 0 0 0 0 d0")
    differences: list = []
    for code, name in names:
        differences += [NumberObject(code), NameObject(name)]
    return DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type3"),
        NameObject("/Name"): NameObject("/T18"),
        NameObject("/FontBBox"): ArrayObject([NumberObject(0)] * 4),
        NameObject("/FontMatrix"): ArrayObject([NumberObject(1), NumberObject(0),
                                                NumberObject(0), NumberObject(1),
                                                NumberObject(0), NumberObject(0)]),
        NameObject("/CharProcs"): DictionaryObject({NameObject(name): writer._add_object(procedure)
                                                    for _, name in names}),
        NameObject("/Encoding"): DictionaryObject({
            NameObject("/Type"): NameObject("/Encoding"),
            NameObject("/Differences"): ArrayObject(differences)}),
        NameObject("/FirstChar"): NumberObject(0),
        NameObject("/LastChar"): NumberObject(255),
        NameObject("/Widths"): ArrayObject([NumberObject(500)] * 256),
    })


def test_a_bitmap_font_of_the_decks_reads_the_character_of_its_code_from_the_table(tmp_path: Path) -> None:
    writer = PdfWriter()
    font = _bitmap_font_by_code(writer, [(65, "/BT"), (66, "/BU"), (14, "/AE"), (11, "/AB"), (160, "/G26")])
    # 65 and 66: the table of a font of a deck; 14 and 11: ligatures (the
    # name of the first is a letter of the library's list) with the
    # letters the table gives; 160: a name of no kind
    deck = ("SOLPS-ITER", "doc/SOLPS_2002_Course/Drifts_xpb.pdf")
    tables = pdffonts.tables_for(*deck)
    assert tables is not None and 10 in tables
    number = _pdf(tmp_path, (font, bytes([65, 66, 14, 11, 160])))
    assert _text(tmp_path / "page.pdf", {number: tables[10]}) == "ABffiff "


def test_the_bitmap_fonts_of_the_decks_hold_characters_and_ligatures(tmp_path: Path) -> None:
    """The table of a bitmap font holds the characters of codes 32 to
    126; outside them, a ligature (ff, fi, fl, ffi) with its letters in
    the fonts that hold one, and a space for every other sign, Greek
    letter or bullet, whose code is the font's own."""
    decks = ("Drifts_xpb", "Carre", "Geometries", "Coupling", "SOLPS6_xpb_II")
    ligatures = 0
    for (repo, rel), fonts in pdffonts.DOCUMENT_FONT_TABLES.items():
        if rel.rsplit("/", 1)[-1][:-4] not in decks:
            continue
        for number, table in fonts.items():
            for code, text in table.items():
                if 32 <= code <= 126:
                    assert text == chr(code), (rel, number, code)    # the character of the code
                elif text in ("ff", "fi", "fl", "ffi"):
                    assert 8 <= code <= 15, (rel, number, code)       # a ligature of the font
                    ligatures += 1
                else:
                    assert text == " ", (rel, number, code)         # or a space
    assert ligatures == 22                                           # nine fonts, their ligature codes


def test_a_name_of_no_kind_takes_the_letter_the_document_s_table_gives(tmp_path: Path) -> None:
    """The arrow of a font of signs: its name is in no list; the page
    shows the arrow, and the document's table says so."""
    font = _named_font("/KPSHBO+Wingdings3", [(_LISTED, "/a2right")], subtype="/TrueType")
    number = _pdf(tmp_path, (font, bytes([_LISTED, 0x41])))
    assert _text(tmp_path / "page.pdf") == " A"
    assert _text(tmp_path / "page.pdf", {number: {_LISTED: _ARROW}}) == _ARROW + "A"


def _checkout() -> Path:
    """The SOLPS-ITER checkout the package sits in (its tools/ holds
    this package), or a skip: it is recognized by its doc folder."""
    root = Path(__file__).resolve().parents[3]
    if not (root / "doc").is_dir():
        pytest.skip("no SOLPS-ITER checkout beside the package")
    return root


def _document(repo: str, rel: str) -> Path:
    """The path of a document of a repository beside the package.  The
    test skips when the repository is not there: SOLPS-Tutorials is an
    optional repository, and a plain clone does not have it."""
    root = _checkout()
    if repo != "SOLPS-ITER" and not (root.parent / repo).is_dir():
        pytest.skip(f"no {repo} repository beside the package")
    return (root if repo == "SOLPS-ITER" else root.parent / repo) / rel


def test_no_name_is_left_as_text_in_the_documents_that_printed_names() -> None:
    """On a checkout: after the repair, the library's list of every
    font of every document of the tables has no name of several letters
    left (it read such a name as text)."""
    import pypdf
    from pypdf._cmap import get_encoding
    documents = [("SOLPS-ITER", "doc/SOLPS_2002_Course/" + deck + ".pdf")
                 for deck in ("Drifts_xpb", "Carre", "Geometries", "Coupling", "SOLPS6_xpb_II")]
    documents += [("SOLPS-ITER", "doc/CPP_2006.pdf"), ("SOLPS-ITER", "doc/Ammonia_report.pdf"),
                  ("SOLPS-ITER", "doc/JNM_463_480.pdf"), ("SOLPS-ITER", "doc/Pressure_correction_speed-up.pdf"),
                  ("SOLPS-ITER", "doc/SOLPS-ITER_3.0.6_Release_Notes.pdf"),
                  ("SOLPS-ITER", "doc/SOLPS_2002_Course/eirene_publ.pdf"),
                  ("SOLPS-Tutorials", "docs/files/Komm_MSc_thesis.pdf"),
                  ("SOLPS-Tutorials", "docs/files/Hromasova_PhD_thesis.pdf")]
    # every path is named before any page is read, so the skip comes first
    paths = [(repo, rel, _document(repo, rel)) for repo, rel in documents]
    for repo, rel, path in paths:
        reader = PdfReader(str(path))
        tables = pdffonts.tables_for(repo, rel)
        treated: set[int] = set()
        left: list = []
        for page in reader.pages:
            pdffonts.repair_page(page, tables, treated)
            for reference in pdffonts.font_references(page.get("/Resources")):
                encoding, _ = get_encoding(reference.get_object())
                for code, text in (encoding.items() if isinstance(encoding, dict) else ()):
                    if isinstance(text, str) and len(text) != 1:
                        left.append((code, text))
        assert not left, (repo, rel, left[:8])


PAGES = [
    ("SOLPS-ITER", "doc/CPP_2006.pdf", 81, ["/radical"], ["√"]),
    ("SOLPS-ITER", "doc/CPP_2006.pdf", 8, ["/c176"], ["°"]),
    ("SOLPS-ITER", "doc/CPP_2006.pdf", 27, ["/c111", "/c240"], ["ο", "×"]),
    ("SOLPS-ITER", "doc/SOLPS_2002_Course/Drifts_xpb.pdf", 1, ["/BW", "/D6", "/CG"], ["Drifts", "Bonnin", "dified"]),
    ("SOLPS-ITER", "doc/SOLPS_2002_Course/Drifts_xpb.pdf", 5, ["/CX"], ["heat fluxes is:"]),
    ("SOLPS-ITER", "doc/SOLPS_2002_Course/Carre.pdf", 1, ["/CC"], ["2. Input files"]),
    ("SOLPS-ITER", "doc/SOLPS_2002_Course/Geometries.pdf", 1, [], ["in the input files"]),
    ("SOLPS-ITER", "doc/SOLPS_2002_Course/Coupling.pdf", 1, [], ["parameters input file"]),
    ("SOLPS-ITER", "doc/SOLPS_2002_Course/SOLPS6_xpb_II.pdf", 2, [], ["V ery effectiv e grid"]),
    ("SOLPS-ITER", "doc/JNM_463_480.pdf", 3, ["/g415", "/g414"], ["Inital ion hea f lu x"]),
    ("SOLPS-ITER", "doc/JNM_463_480.pdf", 2, ["/C18"], []),
    ("SOLPS-Tutorials", "docs/files/Hromasova_PhD_thesis.pdf", 206, ["/zero.taboldstyle", "/a.sc"], ["(ECPD2019)", "European"]),
    ("SOLPS-ITER", "doc/SOLPS-ITER_3.0.6_Release_Notes.pdf", 10, ["/g1869", "/uni0009"], ["The new definition is:"]),
    ("SOLPS-ITER", "doc/SOLPS-ITER_3.0.6_Release_Notes.pdf", 11, ["/barb2right"], ["\N{RIGHTWARDS ARROW} intshrt.trc"]),
    ("SOLPS-ITER", "doc/SOLPS_2002_Course/eirene_publ.pdf", 17, ["/G26"], []),
    ("SOLPS-ITER", "doc/Ammonia_report.pdf", 10, ["/g1863"], []),
    ("SOLPS-ITER", "doc/Ammonia_report.pdf", 23, ["/a2right"], ["\N{RIGHTWARDS ARROW} Nf"]),
    ("SOLPS-ITER", "doc/Pressure_correction_speed-up.pdf", 1, ["/g1862"], []),
    ("SOLPS-Tutorials", "docs/files/Komm_MSc_thesis.pdf", 20, ["/DS"], []),
]


@pytest.mark.parametrize(("repo", "rel", "number", "gone", "there"), PAGES,
                         ids=[f"{rel.rsplit('/', 1)[-1]}:{number}" for _, rel, number, _, _ in PAGES])
def test_the_page_that_printed_a_name_reads_without_it(repo: str, rel: str, number: int,
                                                       gone: list, there: list) -> None:
    path = _document(repo, rel)
    reader = PdfReader(str(path))
    page = reader.pages[number - 1]
    pdffonts.repair_page(page, pdffonts.tables_for(repo, rel), set())
    text = page.extract_text() or ""
    for name in gone:
        assert name not in text, (repo, rel, number, name)
    for letters in there:
        assert letters in text, (repo, rel, number, letters)


def _control(c: str) -> bool:
    return unicodedata.category(c) == "Cc" and c not in "\n\r\t"


_BUDGET = 40     # pages a test of the corpus reads twice: a page costs the library half a second on the floor Python
_CODE = 0x100000  # a printed name is put back as this sign plus its code: no text holds such a sign


@pytest.mark.parametrize(("repo", "rel"),
                         sorted(pdffonts.DOCUMENT_FONT_TABLES),
                         ids=lambda part: str(part).rsplit("/", 1)[-1])
def test_a_document_of_the_corpus_reads_without_a_control_character(
        repo: str, rel: str) -> None:
    """On a checkout, for each document of the tables: its table does
    its work, and only its work, on the pages that use a tabled font
    (the first forty of them: a page costs the library seconds on the
    floor Python).  A table of spaces only is read once: there is no
    letter to compare."""
    from pypdf._cmap import get_encoding
    fonts = pdffonts.DOCUMENT_FONT_TABLES[(repo, rel)]
    path = _document(repo, rel)
    if not path.is_file():
        # a checkout recognized by its doc folder may still have empty
        # submodules (a plain clone, an export): skip, as the sibling
        # below does
        pytest.skip(f"no {rel} in this checkout (its submodules are not populated)")
    spaces_only = all(text.isspace() for table in fonts.values() for text in table.values())
    reader = PdfReader(str(path))
    # the pages that use a tabled font, and the fonts they use
    tabled: list[int] = []
    fonts_on_pages: list = []
    for number, page in enumerate(reader.pages, start=1):
        on_page = [ref.get_object() for ref in pdffonts.font_references(page.get("/Resources"))]
        used = {font.indirect_reference.idnum for font in on_page
                if getattr(font, "indirect_reference", None) is not None}
        if used & set(fonts):
            tabled.append(number)
            fonts_on_pages.extend(on_page)
            if len(tabled) >= _BUDGET:
                break
    assert tabled, (repo, rel)
    # the reading without the tables; and the names the library prints
    # as text today are put back as one sign of their own for the code
    # they stand for (a sign no text holds, so that a code that is a
    # line break is not skipped), so that the walk below meets them as
    # codes; so is a letter the library's list gives a code of a tabled
    # font (a name of that list: the table may read the code otherwise).
    # Asked of the fonts BEFORE the repair: repaired, they read otherwise.
    before = ""
    if not spaces_only:
        printed: dict[str, str] = {}
        for font in fonts_on_pages:
            encoding, _ = get_encoding(font)
            if not isinstance(encoding, dict):
                continue
            info = getattr(font, "indirect_reference", None)
            number = info.idnum if info is not None else None
            for code, text in encoding.items():
                if isinstance(text, str) and len(text) != 1 and text:
                    printed[text] = chr(_CODE + code)
                elif (isinstance(text, str) and len(text) == 1 and text != chr(code)
                      and number in fonts and code in fonts[number]):
                    printed[text] = chr(_CODE + code)
        before = "".join(reader.pages[number - 1].extract_text() or "" for number in tabled)
        for name in sorted(printed, key=len, reverse=True):
            before = before.replace(name, printed[name])
    # the same pages with the tables, as the package gives them
    treated: set[int] = set()
    after_pages = []
    for number in tabled:
        page = reader.pages[number - 1]
        pdffonts.repair_page(page, fonts, treated)
        after_pages.append((number, page.extract_text() or ""))
    after = "".join(text for _, text in after_pages)
    assert not [char for char in after if _control(char)], (repo, rel)
    if spaces_only:
        # the table puts a space in place of the code: no letter to compare
        return
    assert before != after, (repo, rel)
    # every control character became one of its letters (the
    # document's fonts may read one code otherwise); every visible
    # character stands as before, but where a font's program names the
    # code and the document left it without a reading: there the name's
    # letter stands; spaces and line breaks are the library's to place,
    # by the width of each character
    letters: dict[int, set[str]] = {}
    for table in fonts.values():
        for code, text in table.items():
            letters.setdefault(code, set()).add(text)
    named: set[tuple[str, str]] = {(chr(code), text) for font in fonts_on_pages
                                   for code, text in pdffonts._program_letters(font).items()}
    # the letters of the names of the code lists the library does not
    # know, a space included
    listed: set[tuple[str, str]] = {(chr(code), text) for font in fonts_on_pages
                                    for code, text in pdffonts._listed_letters(font).items()}
    kept = "".join(char for char in after if not char.isspace())
    place = 0
    def goes_on(at: int, there: int) -> bool:
        """Whether the next ordinary sign of the old text meets the new
        text where it stands (a letter just taken may be the next
        sign's: then the code was a space here)."""
        while at < len(before) and not _control(before[at]) and before[at].isspace():
            at += 1
        if at >= len(before) or _control(before[at]) or ord(before[at]) >= _CODE:
            return True                   # nothing ordinary follows: nothing to tell
        return there >= len(kept) or kept[there] == before[at]

    for position, char in enumerate(before):
        code = ord(char) - _CODE if ord(char) >= _CODE else None
        if code is None and not _control(char) and char.isspace():
            continue
        if code is None and not _control(char):
            if place < len(kept) and kept[place] == char:
                place += 1
                continue
            stood = next((text for c, text in named
                          if c == char and kept.startswith(text, place)), None)
            if stood is not None:
                place += len(stood)
                continue
        if code is None:
            code = ord(char)             # a control character the library reads for a code
        # a code that stood for a letter the font does not read today:
        # one of its letters (the document's table, the program, the
        # name), or nothing when its letter is a space
        allowed = letters.get(code, set()) | {text for c, text in listed if c == chr(code)}
        choices = sorted(("".join(c for c in text if not c.isspace()) for text in allowed),
                         key=len, reverse=True)
        hit = next((choice for choice in choices if choice and kept.startswith(choice, place)), None)
        if hit and " " in allowed and not goes_on(position + 1, place + len(hit)):
            hit = ""
        if hit is None and any(not text.strip() for text in allowed):
            hit = ""
        assert hit is not None, (repo, rel, position)
        place += len(hit)
    assert place == len(kept), (repo, rel)


def test_the_molecule_table_reads_its_arrows() -> None:
    """The symbol font of the molecule table carries a short letter
    table; its embedded program names the rightwards arrow, which the
    pages print 480 times."""
    rel = "modules/Eirene/Database/AMdata/h2vibr.pdf"
    path = _document("SOLPS-ITER", rel)
    if not path.is_file():
        pytest.skip("no SOLPS-ITER checkout beside the package")
    pages, _, _, error = extract.extract_pdf_pages(path,
                                                   font_tables=pdffonts.tables_for("SOLPS-ITER", rel))
    assert error is None
    after = "".join(text for _, text in pages)
    assert after.count(_ARROW) == 480, after.count(_ARROW)
    assert " v= 0 ! v= 1" not in after
