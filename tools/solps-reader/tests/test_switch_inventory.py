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
