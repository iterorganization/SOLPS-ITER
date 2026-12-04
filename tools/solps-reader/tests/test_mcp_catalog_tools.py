"""The four catalog tools read the user's built catalog.

No argument resolves the catalog home (the one ladder every catalog
verb resolves). A home with no built catalog answers with the build
remedy and the gallery, never a traceback; a built catalog answers
from that home."""
import os
from pathlib import Path

import pytest

from solps_reader import floor, mcp
from test_catalog_build import _catalog_copy, _synthetic_runs


def _isolated_home(tmp_path: Path, monkeypatch) -> Path:
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    monkeypatch.delenv(floor.REPOS_ENV, raising=False)
    monkeypatch.delenv("SOLPS_READER_HOME", raising=False)
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.chdir(tmp_path)
    return home


def test_no_built_catalog_answers_the_remedy(
        tmp_path: Path, monkeypatch) -> None:
    _isolated_home(tmp_path, monkeypatch)
    for call, arg in ((mcp.catalog_summary, ""),
                      (mcp.run_manifest, "run1"),
                      (mcp.run_switches, "run1"),
                      (mcp.switch_runs, "b2mndr_ntim")):
        answer = call(arg)
        assert "no built catalog" in answer, call.__name__
        assert "solps-reader catalog build" in answer, call.__name__
        assert "solps-reader catalog gallery" in answer, call.__name__


def test_explicit_empty_root_answers_the_remedy(
        tmp_path: Path, monkeypatch) -> None:
    _isolated_home(tmp_path, monkeypatch)
    answer = mcp.catalog_summary(str(tmp_path / "elsewhere"))
    assert "no built catalog at" in answer
    assert "solps-reader catalog gallery" in answer


def test_the_built_catalog_answers_without_an_argument(
        checkout_factory, tmp_path: Path, monkeypatch, capfd) -> None:
    """After one ordinary user build the four tools need no path at
    all: the catalog home they already resolve IS the folder the build
    wrote."""
    from solps_reader import cli
    monkeypatch.setenv(floor.REPOS_ENV, str(checkout_factory()))
    home = tmp_path / "nohome"
    home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.chdir(tmp_path)
    cat = _catalog_copy(tmp_path)
    runs = _synthetic_runs(tmp_path)

    assert cli.main(["catalog", "build",
                     "--runs", str(runs), "--catalog", str(cat)]) == 0
    capfd.readouterr()

    summary = mcp.catalog_summary("")
    assert "1 runs" in summary
    assert "myruns/SYNTH1_demo/run1" in summary

    assert "myruns/SYNTH1_demo/run1" in mcp.run_manifest("run1")
    assert "b2eirene" in mcp.run_switches("run1")
    assert "myruns/SYNTH1_demo/run1" in mcp.switch_runs("b2eirene")


def test_search_changelog_finds_log_and_sibling_docs(tmp_path: Path) -> None:
    doc_dir = tmp_path / "doc"
    doc_dir.mkdir()
    log = doc_dir / "LOG"
    log.write_text(
        "2026.05.01\n  enabled drift option in b2mn\n\n"
        "2024.01.10\n  older drift entry\n",
        encoding="utf-8",
    )
    (doc_dir / "drift_notes.pdf").write_bytes(b"%PDF-1.4\n")
    answer = mcp.search_changelog("drift", log_path=str(log))
    assert "LOG:2 [2026.05.01]:" in answer
    assert "LOG:5 [2024.01.10]:" in answer
    assert "doc: drift_notes.pdf" in answer


def test_switch_runs_handles_absent_inventory(
        tmp_path: Path, monkeypatch) -> None:
    import json
    import sys
    catalog_dir = Path(__file__).resolve().parents[1] / "catalog"
    sys.path.insert(0, str(catalog_dir))
    import build_switchsets  # noqa: E402

    _isolated_home(tmp_path, monkeypatch)
    out = tmp_path / "out"
    out.mkdir()
    (out / "index.json").write_text(json.dumps({"runs": []}), encoding="utf-8")
    absence = build_switchsets.InventoryMissing(
        "b2input.xml is not well-formed XML (line 3, column 1)",
        "the file is broken in this checkout",
    )
    art = build_switchsets.build_absent([], absence)
    (out / "switchsets.json").write_text(
        json.dumps(art, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    answer = mcp.switch_runs("b2eirene", str(tmp_path))
    assert "b2input.xml is not well-formed XML" in answer
    assert "the file is broken in this checkout" in answer


def test_mcp_family_column_empty_grid_manifest_traversal_and_missing_log(
        tmp_path: Path, monkeypatch) -> None:
    """Pin the MCP face fixes: switch_runs prints the family (second path
    part), state_summary does not read '.' for empty check_grid_path,
    run_manifest refuses paths escaping out/, and search_changelog names
    an absent changelog file."""
    import json
    _isolated_home(tmp_path, monkeypatch)

    # 1. switch_runs family column
    cat = tmp_path / "cat"
    out = cat / "out"
    out.mkdir(parents=True)
    (out / "index.json").write_text(json.dumps({"runs": []}), encoding="utf-8")
    (out / "switchsets.json").write_text(json.dumps({
        "schema": "catalog-switchsets/1",
        "provenance": {
            "inventory": {"counts": {"switches": 1, "documented": 1}, "md5": "abc"}
        },
        "counts": {"distinct_switches_set": 1},
        "runs": {
            "example-runs/ITER_2275/run_restart": {
                "switches": {"b2eirene": {"value": "1", "vs_default": "same"}}
            }
        },
        "inverted_index": {
            "b2eirene": [{"run": "example-runs/ITER_2275/run_restart"}]
        },
    }), encoding="utf-8")
    sw = mcp.switch_runs("b2eirene", str(cat))
    data_row = [l for l in sw.splitlines() if "run_restart" in l][0]
    cols = data_row.split()
    assert cols[1] == "ITER_2275", data_row

    # 2. run_manifest traversal refusal
    secret = tmp_path / "outside.txt"
    secret.write_text("SECRET_OUTSIDE_CONTENT", encoding="utf-8")
    (out / "index.json").write_text(json.dumps({
        "runs": [{"name": "grp/fam/r1", "manifest": "../../outside.txt"}]
    }), encoding="utf-8")
    man = mcp.run_manifest("r1", str(cat))
    assert "SECRET_OUTSIDE_CONTENT" not in man
    assert "leaves the catalog folder" in man

    # 3. search_changelog missing file
    missing = tmp_path / "doc" / "LOG"
    cl = mcp.search_changelog("drift", str(missing))
    assert "not found" in cl and str(missing) in cl

    # 4. state_summary empty check_grid_path never mentions '.'
    from test_catalog_compare import _write_state_run
    run_dir = _write_state_run(tmp_path / "FAM", "run_a", te=50.0)
    ss = mcp.state_summary(str(run_dir / "b2fstate"), check_grid_path="")
    assert "no b2fgmtry at ." not in ss
    assert "pass check_grid_path to enable" in ss


def test_python_m_solps_reader_cli_entry_point_and_refusal(tmp_path):
    import subprocess
    import sys

    r_help = subprocess.run(
        [sys.executable, "-B", "-m", "solps_reader.cli", "--help"],
        capture_output=True, text=True)
    assert r_help.returncode == 0
    assert "solps-reader" in r_help.stdout.lower()

    r_refuse = subprocess.run(
        [sys.executable, "-B", "-m", "solps_reader.cli",
         "nc", "summary", str(tmp_path / "missing.nc")],
        capture_output=True, text=True)
    assert r_refuse.returncode in (1, 2)
    assert r_refuse.stderr.strip()


def test_mcp_directory_errors_and_switch_runs_count_labels(tmp_path):
    import json
    from solps_reader import mcp

    run_dir = tmp_path / "run_restart"
    run_dir.mkdir()
    r_conv = mcp.run_convergence(str(run_dir))
    assert "is a directory" in r_conv and str(run_dir / "b2time.nc") in r_conv
    r_ft44 = mcp.fort44_summary(str(run_dir))
    assert "is a directory" in r_ft44 and str(run_dir / "fort.44") in r_ft44
    r_ft46 = mcp.fort46_summary(str(run_dir))
    assert "is a directory" in r_ft46 and str(run_dir / "fort.46") in r_ft46
    # Truly missing file still says no such file
    missing = tmp_path / "no-such-b2time.nc"
    assert mcp.run_convergence(str(missing)) == f"ERROR: no such file: {missing}"

    # switch_runs explains both counts when they differ and when they agree
    cat = tmp_path / "cat"
    out = cat / "out"
    out.mkdir(parents=True)
    (out / "index.json").write_text(json.dumps({"runs": []}), encoding="utf-8")
    (out / "switchsets.json").write_text(json.dumps({
        "schema": mcp.SWITCHSETS_SCHEMA,
        "provenance": {"inventory": {"origin": "test", "counts": {"switches": 200, "documented": 190}, "md5": "0" * 32}},
        "counts": {"distinct_switches_set": 1},
        "inverted_index": {"b2mndr_e": [{"run": "r1"}]},
        "runs": {"r1": {"switches": {
            "b2mndr_e": {"value": "1", "vs_default": "same"},
            "undoc_sw": {"value": "1", "vs_default": "unknown"},
        }}},
    }), encoding="utf-8")
    diff_out = mcp.switch_runs("b2mndr_e", str(cat))
    assert "2 distinct switch names set across 1 cataloged runs (every name set; switches indexed: 1)" in diff_out

    # Neighbour: counts agree
    (out / "switchsets.json").write_text(json.dumps({
        "schema": mcp.SWITCHSETS_SCHEMA,
        "provenance": {"inventory": {"origin": "test", "counts": {"switches": 200, "documented": 190}, "md5": "0" * 32}},
        "counts": {"distinct_switches_set": 1},
        "inverted_index": {"b2mndr_e": [{"run": "r1"}]},
        "runs": {"r1": {"switches": {
            "b2mndr_e": {"value": "1", "vs_default": "same"},
        }}},
    }), encoding="utf-8")
    same_out = mcp.switch_runs("b2mndr_e", str(cat))
    assert "1 distinct switch names set across 1 cataloged runs (every name set; switches indexed: 1)" in same_out


@pytest.mark.skipif(
    os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
    reason="POSIX non-root permissions required",
)
def test_catalog_tools_name_a_locked_catalog_home(
        tmp_path: Path, monkeypatch) -> None:
    """The four catalog tools answer the floor's one line when the
    catalog home, by the variable or by the argument, sits under a
    folder that cannot be entered: never a PermissionError (pathlib
    before Python 3.14), never "no built catalog" (pathlib from 3.14
    on) over a catalog that stands."""
    from solps_reader import catalog_sources

    _isolated_home(tmp_path, monkeypatch)
    home = tmp_path / "locked_parent" / "cat"
    (home / "out").mkdir(parents=True)
    (home / "out" / "index.json").write_text('{"runs": []}\n', encoding="utf-8")
    locked = tmp_path / "locked_parent"
    locked.chmod(0o000)
    try:
        monkeypatch.setenv(catalog_sources.CATALOG_HOME_ENV, str(home))
        for call, arg in ((mcp.catalog_summary, ""),
                          (mcp.run_manifest, "run1"),
                          (mcp.run_switches, "run1"),
                          (mcp.switch_runs, "b2mndr_ntim")):
            answer = call(arg)
            assert "cannot enter" in answer and str(locked) in answer, answer
            assert "no built catalog" not in answer
        answer = mcp.catalog_summary(str(home))
        assert "cannot enter" in answer and str(locked) in answer, answer
    finally:
        locked.chmod(0o755)
        monkeypatch.delenv(catalog_sources.CATALOG_HOME_ENV, raising=False)
    # the neighbour: a readable home with no built catalog keeps its remedy
    answer = mcp.catalog_summary(str(tmp_path / "not-built"))
    assert "no built catalog at" in answer and "cannot enter" not in answer
