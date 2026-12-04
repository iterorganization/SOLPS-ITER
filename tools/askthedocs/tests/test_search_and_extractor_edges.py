"""Search edge cases and TeX/HTML/Fortran/PDF extractor edge tests."""
from __future__ import annotations

from pathlib import Path

import pytest

from askthedocs import api, extract, fortran, normalize, pdffonts, search, store


def test_boundary_completions_skips_short_prefix_probes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "t.db"
    conn = store.create(db)
    words = [f"xword{i}" for i in range(40)]
    store.insert_chunks(
        conn,
        [
            store.Chunk(
                chunk_id="a" * 40,
                source="s",
                cluster="docs",
                section="S",
                page=1,
                text="drifts " + " ".join(words),
            )
        ],
    )
    conn.commit()
    conn.close()

    conn = store.open_readonly(db)
    try:
        calls = 0
        orig = search._count_matches

        def counted(*a, **k):
            nonlocal calls
            calls += 1
            return orig(*a, **k)

        monkeypatch.setattr(search, "_count_matches", counted)
        rows, dym, sep = search.boundary_completions(conn, "drifts x")
        assert rows == []
        assert dym is None
        assert calls <= 2
        assert ("drifts", 1) in sep

        calls = 0
        rows2, dym2, _ = search.boundary_completions(conn, "drifts xwo")
        assert rows2 and dym2 is not None
    finally:
        conn.close()


def test_partner_preserves_short_and_stem_s_words(tmp_path: Path) -> None:
    for word in ("gas", "as", "is", "loss", "mass", "solps", "adas", "species"):
        assert search._partner(word) == word
    assert search._partner("drifts") == "drift"
    assert search._partner("drift") == "drifts"
    assert search._partner("pedestals") == "pedestal"

    db = tmp_path / "gas.db"
    conn = store.create(db)
    store.insert_chunks(
        conn,
        [
            store.Chunk(
                chunk_id="1" * 40,
                source="s",
                cluster="docs",
                section="Gas",
                page=1,
                text="neutral gas puffing in divertor",
            ),
            store.Chunk(
                chunk_id="2" * 40,
                source="s",
                cluster="docs",
                section="Ga",
                page=2,
                text="gallium ga element only",
            ),
        ],
    )
    conn.commit()
    conn.close()

    res = api.search("gas", db_path=db)
    assert res.total == 1
    assert res.hits[0].section == "Gas"


def test_normalize_drops_soft_hyphen_and_joins_indented_hyphenation(
    tmp_path: Path,
) -> None:
    chunks = [
        store.Chunk(
            chunk_id="b" * 40,
            source="s",
            cluster="docs",
            section="S",
            page=1,
            text="tempera\u00adture and hy-\n   phenated",
        ),
        store.Chunk(
            chunk_id="c" * 40,
            source="s",
            cluster="docs",
            section="S",
            page=2,
            text="temperature hyphenated",
        ),
    ]
    out, stats = normalize.normalize_chunks(chunks)
    assert "temperature" in out[0].text
    assert "\u00ad" not in out[0].text
    assert "hyphenated" in out[0].text
    assert stats.hyphen_joins >= 1

    db = tmp_path / "soft.db"
    conn = store.create(db)
    store.insert_chunks(conn, out)
    conn.commit()
    conn.close()
    res = api.search("temperature", db_path=db)
    assert res.total == 2


def test_tex_texorpdfstring_and_commented_begin_document(tmp_path: Path) -> None:
    cleaned = extract.clean_tex(r"\texorpdfstring{Electron $T_e$}{Electron Te}")
    assert "Electron" in cleaned
    assert cleaned.count("Electron") == 1

    tex = tmp_path / "sample.tex"
    tex.write_text(
        "Lead paragraph.\n"
        "%\\begin{document}\n"
        "Body paragraph.\n",
        encoding="utf-8",
    )
    body, _ = extract._read_body(tex)
    assert "Lead paragraph." in body
    assert "Body paragraph." in body


def test_html_unclosed_p_inside_td_separates_cells() -> None:
    parser = extract._WordHTMLParser()
    parser.feed("<table><tr><td><p>cell1</td><td><p>cell2</td></tr></table>")
    assert parser.paragraphs == ["cell1", "cell2"]


def test_fortran_interface_trailing_comment_and_col6_continuation() -> None:
    lines = [
        "      SUBROUTINE outer_sub ! trailing comment",
        "      INTERFACE",
        "        SUBROUTINE iface_proc(x)",
        "        END SUBROUTINE iface_proc",
        "      END INTERFACE",
        "      x = 1",
        "     & subroutine not_a_sub(y)",
        "      END SUBROUTINE outer_sub",
    ]
    units = fortran.parse_units(lines, fixed_form=True)
    assert len(units) == 1
    assert units[0]["kind"] == "subroutine"
    assert units[0]["name"] == "outer_sub"
    assert units[0]["start"] == 1
    assert units[0]["end"] == 8


def test_pdffonts_font_references_breaks_form_cycles() -> None:
    class FakeRef:
        def __init__(self, obj):
            self._obj = obj

        def get_object(self):
            return self._obj

    form = {"/Subtype": "/Form"}
    resources = {
        "/Font": {"/F1": "font_ref_1"},
        "/XObject": {"/Fm0": FakeRef(form)},
    }
    form["/Resources"] = resources
    refs = list(pdffonts.font_references(resources))
    assert refs == ["font_ref_1"]
