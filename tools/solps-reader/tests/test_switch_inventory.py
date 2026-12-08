"""The switch-inventory twin + the catalog build's freshness gate.

The twin module is byte-identical with askthedocs's copy (the gate
below fails the suite on drift; each package carries the same gate,
so a one-sided change goes red in whichever suite runs).  The
freshness units pin this behavior: unchanged switch sources
reuse the cached inventory, moved sources rebuild it BEFORE any
classification, and the classification always derives from the
current inventory, never from the cached copy's age.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from solps_reader import floor

CATALOG = Path(__file__).resolve().parents[1] / "catalog"
sys.path.insert(0, str(CATALOG))

import build_switchsets  # noqa: E402
from solps_reader import switch_inventory  # noqa: E402
from test_catalog_build import _write_run  # noqa: E402

TWIN = (Path(__file__).resolve().parents[2] / "askthedocs" / "src"
        / "askthedocs" / "switch_inventory.py")
MINE = Path(__file__).resolve().parents[1] / "src" / "solps_reader" / "switch_inventory.py"


def test_the_twin_module_is_byte_identical():
    """Both copies are read from the checkout, never from an installed
    one: an install made before a change to one twin would hide it."""
    if not TWIN.is_file():
        pytest.skip("the sibling package is not beside this one")
    assert MINE.read_bytes() == TWIN.read_bytes(), (
        "the switch-inventory twins diverged: change both or neither")


# ------------------------------------------------------ fingerprint units

def test_fingerprint_is_stable_until_a_source_moves(
        tmp_path: Path, checkout_factory) -> None:
    repos = checkout_factory()
    iter_repo = repos / "SOLPS-ITER"
    fp1 = build_switchsets.fingerprint_sources(iter_repo)
    fp2 = build_switchsets.fingerprint_sources(iter_repo)
    assert fp1 == fp2
    b2input = (iter_repo / "modules" / "B2.5" / "src" / "documentation"
               / "b2input.xml")
    before = b2input.read_text(encoding="utf-8")
    b2input.write_text(before + "<!-- touched -->\n", encoding="utf-8")
    assert build_switchsets.fingerprint_sources(iter_repo) != fp1


def test_a_new_census_source_moves_the_fingerprint(
        tmp_path: Path, checkout_factory) -> None:
    repos = checkout_factory()
    iter_repo = repos / "SOLPS-ITER"
    fp = build_switchsets.fingerprint_sources(iter_repo)
    src = iter_repo / "modules" / "B2.5" / "src" / "driver"
    src.mkdir(parents=True)
    (src / "newcode.F").write_text(
        "      call ipgetr('synth_new_switch', rvar)\n", encoding="ascii")
    assert build_switchsets.fingerprint_sources(iter_repo) != fp


# --------------------------------------------- build / reuse / classification

def _run_builder(runs: Path, sources: Path, out: Path) -> None:
    rc = build_switchsets.main(
        ["--runs", str(runs), "--no-examples",
         "--sources", str(sources), "--out", str(out)])
    assert rc in (None, 0)


def _deck_run(tmp: Path) -> Path:
    """One family with one run carrying the one-switch deck the
    classification tests flip (the house run writer: markers plus
    the hard-required b2time.nc)."""
    runs = tmp / "myruns"
    _write_run(runs / "SYNTH1_demo")
    return runs


def _write_purity_checkout(checkout_factory, base: str,
                           default: str) -> Path:
    """A checkout whose b2input.xml documents the synthetic deck's
    one switch (b2eirene) with the given default (a fresh base per
    call: the factory is one root per invocation)."""
    repos = checkout_factory(base=base)
    b2input = (repos / "SOLPS-ITER" / "modules" / "B2.5" / "src"
               / "documentation" / "b2input.xml")
    b2input.write_text(
        "<modules>\n<module name=\"b2mn.dat\">\n"
        f"<switch><name>b2eirene</name><default>{default}</default>"
        "<type>logical</type>"
        "<description>synthetic documented switch</description>"
        "</switch>\n"
        "</module>\n</modules>\n",
        encoding="utf-8")
    return repos


def test_first_build_rebuilds_second_reuses(
        tmp_path: Path, checkout_factory, monkeypatch, capfd) -> None:
    monkeypatch.setenv(floor.REPOS_ENV, str(checkout_factory()))
    runs = _deck_run(tmp_path)
    sources = tmp_path / "home" / "sources.json"
    out = tmp_path / "out"
    _run_builder(runs, sources, out)
    first = capfd.readouterr().out
    assert "switch inventory: built from" in first
    art1 = (out / "switchsets.json").read_text(encoding="utf-8")
    _run_builder(runs, sources, out)
    second = capfd.readouterr().out
    assert "switch inventory: reused, sources unchanged" in second
    # built or reused, the artifact is byte-identical (content
    # identity only; the verdict is a stdout line, never artifact
    # state; the golden gate depends on this)
    assert (out / "switchsets.json").read_text(encoding="utf-8") == art1


def test_a_touched_switch_source_rebuilds(
        tmp_path: Path, checkout_factory, monkeypatch, capfd) -> None:
    repos = checkout_factory()
    monkeypatch.setenv(floor.REPOS_ENV, str(repos))
    runs = _deck_run(tmp_path)
    sources = tmp_path / "home" / "sources.json"
    out = tmp_path / "out"
    _run_builder(runs, sources, out)
    capfd.readouterr()
    b2input = (repos / "SOLPS-ITER" / "modules" / "B2.5" / "src"
               / "documentation" / "b2input.xml")
    b2input.write_bytes(b2input.read_bytes())
    # the rewrite alone may keep its timestamp: on a filesystem with
    # coarse timestamps two writes in one instant read as one, and the
    # reader would rightly see no change. Move the time by hand
    later = b2input.stat().st_mtime + 1
    os.utime(b2input, (later, later))
    _run_builder(runs, sources, out)
    assert "switch inventory: built from" in capfd.readouterr().out


def test_classification_follows_the_inventory_not_the_cached_copy(
        tmp_path: Path, checkout_factory, monkeypatch) -> None:
    """The purity guarantee: a change that touches ONLY the
    switch sources moves every affected classification on the next
    build.  The run dirs are untouched between builds, so anything
    cached against them must not be able to freeze the old verdict."""
    runs = _deck_run(tmp_path)
    sources = tmp_path / "home" / "sources.json"
    out = tmp_path / "out"

    monkeypatch.setenv(floor.REPOS_ENV,
                       str(_write_purity_checkout(checkout_factory,
                                                  "repos1", ".false.")))
    _run_builder(runs, sources, out)
    art = json.loads((out / "switchsets.json").read_text(encoding="utf-8"))
    vs = art["runs"]["myruns/SYNTH1_demo/run1"]["switches"]["b2eirene"]
    assert vs["vs_default"] == "differs" and vs["default"] == ".false."

    # only the documented default moves: same checkout shape, new
    # repos root (its own b2input.xml), run bytes identical
    monkeypatch.setenv(floor.REPOS_ENV,
                       str(_write_purity_checkout(checkout_factory,
                                                  "repos2", ".true.")))
    _run_builder(runs, sources, out)
    art = json.loads((out / "switchsets.json").read_text(encoding="utf-8"))
    vs = art["runs"]["myruns/SYNTH1_demo/run1"]["switches"]["b2eirene"]
    assert vs["vs_default"] == "same" and vs["default"] == ".true."


def test_absent_artifact_keeps_builds_exact_shape(
        tmp_path: Path, checkout_factory, monkeypatch) -> None:
    monkeypatch.setenv(floor.REPOS_ENV, str(checkout_factory()))
    runs = _deck_run(tmp_path)
    sources = tmp_path / "home" / "sources.json"
    out = tmp_path / "out"
    _run_builder(runs, sources, out)
    full = json.loads((out / "switchsets.json").read_text(encoding="utf-8"))
    miss = build_switchsets.InventoryMissing(
        "no SOLPS-ITER checkout the floor ladder could resolve", "remedy")
    # the same one-shot group set the builder itself resolved above
    # (--runs + --no-examples): never the runs ladder, whose recorded
    # rung belongs to the real machine, not to this test
    groups = build_switchsets.runs_source.resolve_groups(
        [str(runs)], include_examples=False)
    absent = build_switchsets.build_absent(groups, miss)
    assert set(absent) == set(full), (
        "the named-absence artifact must keep build()'s exact "
        "top-level shape so every consumer renders it unchanged")
    assert absent["provenance"]["inventory"]["origin"] == "absent"
    assert absent["counts"]["absent_runs"] == len(absent["absent"])


def test_builder_degrades_named_when_no_checkout_resolves(
        tmp_path: Path, monkeypatch, capfd) -> None:
    """The builder itself never refuses and never tracebacks floorless
    (the CLI's analysis gate owns that refusal one level up): called
    directly with no resolvable checkout it emits the named-absence
    artifact, exit clean, the reason on stdout."""
    monkeypatch.delenv(floor.REPOS_ENV, raising=False)
    monkeypatch.delenv("SOLPSTOP", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "nohome"))
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "nohome")
    monkeypatch.chdir(tmp_path)
    runs = _deck_run(tmp_path)
    sources = tmp_path / "home" / "sources.json"
    out = tmp_path / "out"
    _run_builder(runs, sources, out)
    captured = capfd.readouterr()
    assert "switch classification skipped" in captured.out
    assert "no SOLPS-ITER checkout" in captured.out
    ss = json.loads((out / "switchsets.json").read_text(encoding="utf-8"))
    assert ss["provenance"]["inventory"]["origin"] == "absent"
    assert ss["counts"]["absent_runs"] == 1
    assert "no switch inventory" in ss["absent"]["myruns/SYNTH1_demo/run1"]


def test_census_skips_fortran_comments_and_finds_multiple_calls(tmp_path: Path) -> None:
    src = tmp_path / "modules" / "B2.5" / "src"
    src.mkdir(parents=True)
    (src / "fixed.F").write_text(
        "c      call ipgeti('comment_c', a)\n"
        "C      call ipgeti('comment_C', a)\n"
        "*      call ipgeti('comment_star', a)\n"
        "  !    call ipgeti('comment_bang', a)\n"
        "      call ipgeti('active_one', a) ! call ipgetr('trailing_comment', b)\n"
        "      call ipgeti('two_a', a); call ipgetr('two_b', b)\n"
        "      call ipgetc('with!bang', s) ! trailing\n",
        encoding="ascii",
    )
    (src / "free.F90").write_text(
        "! call ipgeti('f90_comment', a)\n"
        "call ipgetr('f90_active', x) ! call ipgeti('f90_trail', y)\n",
        encoding="ascii",
    )
    reads = switch_inventory.census_reads(tmp_path)
    assert sorted(reads) == ["active_one", "f90_active", "two_a", "two_b", "with!bang"]


def test_documented_defaults_missing_module_raises_value_error(tmp_path: Path) -> None:
    doc = tmp_path / "modules" / "B2.5" / "src" / "documentation"
    doc.mkdir(parents=True)
    (doc / "b2input.xml").write_text(
        "<modules><module name='other'/></modules>\n", encoding="utf-8"
    )
    with pytest.raises(ValueError, match="b2mn.dat"):
        switch_inventory.documented_defaults(tmp_path)


def test_wildcards_and_switchgroup_guard_in_switchsets(
        tmp_path: Path, checkout_factory, monkeypatch) -> None:
    """'*' and '.' wildcards in b2input.xml resolve concrete switches
    (both Fortran-censused and dynamic names like b2tral_amfact_001),
    guarded suffix <switchgroup> patterns like b2._iout resolve verified
    Fortran read sites, and broad heading groups never hide typos."""
    repos = checkout_factory(base="repos_wild")
    src = repos / "SOLPS-ITER" / "modules" / "B2.5" / "src"
    (src / "transport").mkdir(parents=True, exist_ok=True)
    (src / "transport" / "b2tqna.F").write_text(
        "      call ipgetr('b2tqna_alfa1', a1)\n"
        "      call ipgetr('b2tqna_alfa2', a2)\n"
        "      call ipgeti('b2nxfx_iout', io)\n",
        encoding="ascii",
    )
    (src / "documentation" / "b2input.xml").write_text(
        "<modules><module name='b2mn.dat'>\n"
        "<switch><name>b2tqna_alfa*</name><default>0.0</default>"
        "<type>real</type><description>alfa</description></switch>\n"
        "<switch><name>b2tral_amfact_***</name><default>1.0</default>"
        "<type>real</type><description>mass factor</description></switch>\n"
        "<switchgroup><name>b2._iout</name>"
        "<description>routine debug output</description>"
        "<switch><name>b2wdat_iout</name><default>0</default>"
        "<type>integer</type></switch></switchgroup>\n"
        "<switchgroup><name>eirene_*</name>"
        "<description>heading only</description>"
        "<switch><name>eirene_na_min</name><default>0</default></switch>"
        "</switchgroup>\n"
        "</module></modules>\n",
        encoding="utf-8",
    )
    monkeypatch.setenv(floor.REPOS_ENV, str(repos))
    runs = tmp_path / "myruns"
    _write_run(runs / "SYNTH_wild")
    (runs / "SYNTH_wild" / "run1" / "b2mn.dat").write_text(
        "*endphy\n"
        "'b2tqna_alfa1' '0.0'\n"
        "'b2tqna_alfa2' '0.3'\n"
        "'b2nxfx_iout' '0'\n"
        "'b2tral_amfact_001' '1.0'\n"
        "'b2bogus_iout' '1'\n"
        "'eirene_typo' '1'\n",
        encoding="ascii",
    )
    sources = tmp_path / "home" / "sources.json"
    out = tmp_path / "out"
    _run_builder(runs, sources, out)
    art = json.loads((out / "switchsets.json").read_text(encoding="utf-8"))
    run_entry = art["runs"]["myruns/SYNTH_wild/run1"]
    sw = run_entry["switches"]
    assert sw["b2tqna_alfa1"]["vs_default"] == "same"
    assert sw["b2tqna_alfa1"]["default"] == "0.0"
    assert sw["b2tqna_alfa1"]["matched_pattern"] == "b2tqna_alfa*"
    assert sw["b2tqna_alfa2"]["vs_default"] == "differs"
    assert sw["b2tqna_alfa2"]["default"] == "0.0"
    assert sw["b2nxfx_iout"]["vs_default"] == "same"
    assert sw["b2nxfx_iout"]["default"] == "0"
    assert sw["b2nxfx_iout"]["matched_pattern"] == "b2._iout"
    # dynamic switch not in Fortran literal census matches <switch> wildcard
    assert sw["b2tral_amfact_001"]["vs_default"] == "same"
    assert sw["b2tral_amfact_001"]["default"] == "1.0"
    assert sw["b2tral_amfact_001"]["matched_pattern"] == "b2tral_amfact_***"
    assert "b2tral_amfact_001" in art["inverted_index"]
    # typo not in Fortran census and broad heading group stay unknown
    assert sw["b2bogus_iout"]["vs_default"] == "unknown_to_inventory"
    assert sw["eirene_typo"]["vs_default"] == "unknown_to_inventory"
    assert run_entry["unknown_to_inventory"] == ["b2bogus_iout", "eirene_typo"]


def test_obsolete_prohibited_category_precedence_html_and_mcp(
        tmp_path: Path, checkout_factory, monkeypatch) -> None:
    """Switches listed in B2.5's ipprhp classify as obsolete/prohibited
    even if still documented in b2input.xml, carry their replacement
    guidance into switchsets.json, HTML pages, and MCP tools, and are
    excluded from unknown_to_inventory and documented_not_set."""
    import build_catalog
    from solps_reader import mcp

    repos = checkout_factory(base="repos_prohib")
    src = repos / "SOLPS-ITER" / "modules" / "B2.5" / "src"
    (src / "utility").mkdir(parents=True, exist_ok=True)
    (src / "utility" / "b2mod_ipmain.F").write_text(
        "      subroutine ipprhp ()\n"
        "      select case (ipnam(ip))\n"
        "      case ('b2trcl_conductive limit')\n"
        "        write (*,'(a)') 'Prohibited switch',\n"
        "     &   trim(ipnam(ip)),'Use b2trcl_conductive_limit instead'\n"
        "      case ('b2npmo_modvis')\n"
        "        write (*,'(a)') 'Prohibited switch',\n"
        "     &   trim(ipnam(ip)),'Now obsolete'\n"
        "      case ('eirene_lhalpha')\n"
        "        write (*,'(a)') 'Prohibited switch',\n"
        "     &   trim(ipnam(ip)),'Use \"DEFINE_LINES\" in block 12 '//\n"
        "     &   'of Eirene input file instead'\n"
        "      case ('b2agdr_redef_pbs','b2mndr_redef_pbs')\n"
        "        write (*,'(a)') 'Prohibited switch',\n"
        "     &   trim(ipnam(ip)),'Deprecated, '//\n"
        "     &   're-run b2ag using \"b2agdr_redef_gmtry\"'\n"
        "      case default\n"
        "        prohib = .false.\n"
        "      end select\n"
        "      end subroutine ipprhp\n",
        encoding="ascii",
    )
    (src / "documentation" / "b2input.xml").write_text(
        "<modules><module name='b2mn.dat'>\n"
        "<switch><name>b2eirene</name><default>.true.</default>"
        "<type>logical</type><description>ok</description></switch>\n"
        "<switch><name>eirene_lhalpha</name><default>1</default>"
        "<type>integer</type><description>stale doc</description></switch>\n"
        "</module></modules>\n",
        encoding="utf-8",
    )
    monkeypatch.setenv(floor.REPOS_ENV, str(repos))
    runs = tmp_path / "myruns"
    _write_run(runs / "SYNTH_prohib")
    (runs / "SYNTH_prohib" / "run1" / "b2mn.dat").write_text(
        "*endphy\n"
        "'b2eirene' '.true.'\n"
        "'b2npmo_modvis' '1'\n"
        "'b2trcl_conductive limit' '1'\n"
        "'eirene_lhalpha' '1'\n"
        "'b2agdr_redef_pbs' '1'\n",
        encoding="ascii",
    )
    sources = tmp_path / "home" / "sources.json"
    cat_root = tmp_path / "cat"
    out = cat_root / "out"
    _run_builder(runs, sources, out)
    art = json.loads((out / "switchsets.json").read_text(encoding="utf-8"))
    run_name = "myruns/SYNTH_prohib/run1"
    run_entry = art["runs"][run_name]
    sw = run_entry["switches"]
    assert sw["b2eirene"]["vs_default"] == "same"
    for name in ("b2npmo_modvis", "b2trcl_conductive limit",
                 "eirene_lhalpha", "b2agdr_redef_pbs"):
        assert sw[name]["vs_default"] == "obsolete/prohibited"
        assert sw[name]["prohibited_message"]
        assert name in art["inverted_index"]
    assert run_entry["unknown_to_inventory"] == []
    assert run_entry["documented_false"]["count"] == 0
    assert run_entry["obsolete_prohibited"]["count"] == 4
    assert art["counts"]["obsolete/prohibited"] == 4
    assert "b2mndr_redef_pbs" not in art["documented_not_set"]

    # HTML rendering on run page and switch index
    run_html = build_catalog.switches_section(run_entry)
    assert "obsolete/prohibited" in run_html
    assert "Obsolete / prohibited switches" in run_html
    assert "Use b2trcl_conductive_limit instead" in run_html
    idx_html = build_catalog.build_switches_page(art, "0" * 32)
    assert 'data-filter-contains="obsolete/prohibited"' in idx_html
    assert "b2npmo_modvis" in idx_html
    assert "Now obsolete" in idx_html

    # MCP rendering
    (out / "index.json").write_text("{}", encoding="utf-8")
    rs = mcp.run_switches("SYNTH_prohib", catalog_dir=str(cat_root))
    assert "obsolete/prohibited" in rs
    assert "Use b2trcl_conductive_limit instead" in rs
    sr = mcp.switch_runs("b2npmo_modvis", catalog_dir=str(cat_root))
    assert "obsolete/prohibited" in sr
    assert "Now obsolete" in sr
