"""The switch-inventory twin gate, askthedocs side.

The extraction module is byte-identical with solps_reader's copy; the
gate test below fails the suite when one copy changes without the
other (the reader side carries the same gate, so whichever suite
runs catches a one-sided change).  The extraction semantics
themselves are pinned end to end by the store-build and corpus
suites; the reader side pins the freshness and classification units.
"""

from __future__ import annotations

from pathlib import Path

from askthedocs import switch_inventory

TWIN = (Path(__file__).resolve().parents[2] / "solps-reader" / "src"
        / "solps_reader" / "switch_inventory.py")
MINE = Path(__file__).resolve().parents[1] / "src" / "askthedocs" / "switch_inventory.py"


def test_the_twin_module_is_byte_identical():
    """Both copies are read from the checkout, never from an installed
    one: an install made before a change to one twin would hide it."""
    if not TWIN.is_file():
        import pytest
        pytest.skip("the sibling package is not beside this one")
    assert MINE.read_bytes() == TWIN.read_bytes(), (
        "the switch-inventory twins diverged: change both or neither")


def test_the_askthedocs_face_reexports_the_twin():
    # the names earlier callers used on askthedocs.switches keep
    # resolving (setup counts entries, state fingerprints the two
    # documentation files, the build writes the payload)
    from askthedocs import switches
    for name in ("inventory", "write_inventory", "census_reads",
                 "documented_defaults", "B2INPUT", "ENTITIES",
                 "PARSER_CITE", "SCHEMA"):
        assert getattr(switches, name) is getattr(switch_inventory, name)


def test_census_skips_comments_and_missing_module_raises_value_error(tmp_path: Path):
    import pytest

    src = tmp_path / "modules" / "B2.5" / "src"
    src.mkdir(parents=True)
    (src / "demo.F").write_text(
        "c call ipgeti('skip_c', a)\n"
        "! call ipgeti('skip_bang', a)\n"
        "      call ipgeti('keep_a', a); call ipgetr('keep_b', b) ! call ipgeti('skip_tail', c)\n",
        encoding="ascii",
    )
    assert sorted(switch_inventory.census_reads(tmp_path)) == ["keep_a", "keep_b"]

    doc = src / "documentation"
    doc.mkdir()
    (doc / "b2input.xml").write_text("<modules></modules>\n", encoding="utf-8")
    with pytest.raises(ValueError, match="b2mn.dat"):
        switch_inventory.documented_defaults(tmp_path)
