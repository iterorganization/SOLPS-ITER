"""The compare verb: recorded A/B comparisons, their decks, their
pages, and the honest skips.

Everything synthetic: two runs folders whose runs carry full-record
b2fstate (the 16 unconditional records of read_b2fstate.m:59-78 — the
minimal file the state diff accepts), a copied catalog tree, and the
CLI driven end to end: add the groups, compare across them, open the
built site's pair page.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest

from solps_reader import catalog_sources as src
from solps_reader import cli
from solps_reader import floor

CATALOG = Path(__file__).resolve().parents[1] / "catalog"
sys.path.insert(0, str(CATALOG))


# ---------------------------------------------------------------- fixtures

NX, NY, NS = 4, 6, 2
N2 = (NX + 2) * (NY + 2)
_STATE_RECORDS = (
    ("na", N2 * NS), ("ne", N2), ("ua", N2 * NS), ("uadia", 2 * N2 * NS),
    ("te", N2), ("ti", N2), ("po", N2), ("fna", 2 * N2 * NS),
    ("fhe", 2 * N2), ("fhi", 2 * N2), ("fch", 2 * N2), ("fch_32", 2 * N2),
    ("fch_52", 2 * N2), ("kinrgy", N2 * NS), ("time", 1), ("fch_p", N2),
)


def _write_b2time(path: Path) -> None:
    from scipy.io import netcdf_file as NetCDFFile
    nc = NetCDFFile(str(path), "w")
    nc.createDimension("time", None)
    t = nc.createVariable("timesa", "d", ("time",))
    t[:] = np.linspace(0.0, 1.0, 8)
    m = nc.createVariable("tmne", "d", ("time",))
    m[:] = np.array([1.0] * 7 + [1.001])
    nc.close()


def _write_state_run(family: Path, name: str, *, te: float = 100.0,
                     nx: int = NX,
                     git: str = "eirenehash00000000000000000000000000000",
                     deck_note: str = ""
                     ) -> Path:
    """One synthetic run carrying a FULL-record b2fstate (16
    unconditional records) plus the catalog's other required files —
    the minimal run the state diff can deck against.  ``git`` is the
    fort.44 code stamp (the recorded pair page's code-delta line
    reads it)."""
    n2 = (nx + 2) * (NY + 2)
    counts = {"na": n2 * NS, "ne": n2, "ua": n2 * NS,
              "uadia": 2 * n2 * NS, "te": n2, "ti": n2, "po": n2,
              "fna": 2 * n2 * NS, "fhe": 2 * n2, "fhi": 2 * n2,
              "fch": 2 * n2, "fch_32": 2 * n2, "fch_52": 2 * n2,
              "kinrgy": n2 * NS, "time": 1, "fch_p": n2}
    run = family / name
    run.mkdir(parents=True)
    (run / "fort.44").write_text(
        f"2 3 20170328 {git}\n"
        "1 0 0\n"
        "H\n",
        encoding="ascii")
    _write_b2time(run / "b2time.nc")
    (run / "b2mn.dat").write_text(
        f"* synthetic deck{deck_note}\n*endphy\n'b2eirene'   '.true.'\n",
        encoding="latin-1")
    with open(run / "b2fstate", "w", encoding="ascii") as fh:
        fh.write("VERSION03.000.010 synth\n")
        fh.write(f"*cf:    {'int':<8}{3:>12}    {'nx,ny,ns':<32}\n")
        fh.write(f" {nx} {NY} {NS}\n")
        fh.write(f"*cf:    {'char':<8}{5:>12}    {'label':<32}\n synth\n")
        for nm, vals in (("zamin", [0.0, 1.0]), ("zamax", [1.0, 1.0]),
                         ("zn", [1.0, 1.0]), ("am", [2.0, 2.0])):
            fh.write(f"*cf:    {'real':<8}{len(vals):>12}    {nm:<32}\n")
            fh.write(" " + " ".join(f"{float(v):.17E}" for v in vals)
                     + "\n")
        for nm, n in counts.items():
            v = te if nm == "te" else (1.5 if nm == "time" else 300.0)
            fh.write(f"*cf:    {'real':<8}{n:>12}    {nm:<32}\n")
            for i in range(0, n, 6):
                fh.write(" " + " ".join(
                    f"{float(v):.17E}" for _ in range(min(6, n - i)))
                    + "\n")
    return run


def _catalog_copy(tmp: Path) -> Path:
    dst = tmp / "pkg" / "catalog"
    shutil.copytree(
        CATALOG, dst,
        ignore=shutil.ignore_patterns("out", "__pycache__", "*.pyc"))
    return dst


def _home(tmp: Path) -> Path:
    home = tmp / "home"
    home.mkdir(exist_ok=True)
    return home


def _share_out(home: Path) -> Path:
    return (home / ".local" / "share" / "solps_reader" / "catalog"
            / "out")


# ------------------------------------------------------------ the module

def test_comparison_record_roundtrip(tmp_path: Path) -> None:
    path = src.sources_path(_home(tmp_path))
    entry = src.add_comparison(path, "alpha/FAM/run1", "beta/FAM/run1")
    assert entry == {"a": "alpha/FAM/run1", "b": "beta/FAM/run1"}
    with pytest.raises(src.SourcesError) as ei:   # either order
        src.add_comparison(path, "beta/FAM/run1", "alpha/FAM/run1")
    assert "already recorded" in str(ei.value)
    removed = src.remove_comparison(path, "beta/FAM/run1",
                                    "alpha/FAM/run1")
    assert removed["a"] == "alpha/FAM/run1"
    with pytest.raises(src.SourcesError) as ei:
        src.remove_comparison(path, "a/F/r", "b/F/r")
    assert "none recorded" in str(ei.value)


def test_comparison_record_refuses_bad_selectors(tmp_path: Path) -> None:
    path = src.sources_path(_home(tmp_path))
    with pytest.raises(src.SourcesError) as ei:
        src.add_comparison(path, "run1", "alpha/FAM/run2")
    assert "group-qualified" in str(ei.value)
    with pytest.raises(src.SourcesError) as ei:
        src.add_comparison(path, "a/F/r", "a/F/r")
    assert "DIFFERENT" in str(ei.value)


# ------------------------------------------------------ the verb, end to end

def test_compare_cross_group_builds_deck_and_page(
        checkout_factory, tmp_path: Path, monkeypatch, capfd) -> None:
    """The everyday arc: two groups added, one cross-group comparison
    recorded, the build's pair-deck stage writes the deck into the
    out tree, the site stages its page, the landing links it."""
    monkeypatch.setenv(floor.REPOS_ENV, str(checkout_factory()))
    monkeypatch.setattr(Path, "home", lambda: _home(tmp_path))
    monkeypatch.chdir(tmp_path)
    cat = _catalog_copy(tmp_path)
    arch, curr = tmp_path / "archive", tmp_path / "current"
    _write_state_run(arch / "FAM_A", "run1", te=100.0)
    _write_state_run(curr / "FAM_B", "run1", te=110.0)
    assert cli.main(["catalog", "add", str(arch)]) == 0
    assert cli.main(["catalog", "add", str(curr)]) == 0
    capfd.readouterr()

    rc = cli.main(["catalog", "compare",
                   "archive/FAM_A/run1", "current/FAM_B/run1",
                   "--no-build"])
    out = capfd.readouterr().out
    assert rc == 0
    assert "recorded archive/FAM_A/run1 vs current/FAM_B/run1" in out

    rc = cli.main(["catalog", "build", "--catalog", str(cat)])
    res = capfd.readouterr()
    assert rc == 0, res.err + res.out
    out = res.out
    assert "1 recorded-pair page" in out

    out_tree = _share_out(_home(tmp_path))
    deck = (out_tree / "figures" / "compare"
            / "archive__FAM_A__run1__vs__current__FAM_B__run1__diff")
    assert (deck / "diff_summary.txt").is_file()
    # the summary's first line names the pair as it was recorded
    assert (deck / "diff_summary.txt").read_text(
        encoding="utf-8").splitlines()[0] == \
        "state diff: A archive/FAM_A/run1 -> B current/FAM_B/run1"
    assert any(p.suffix == ".png" for p in deck.iterdir())
    page = (out_tree / "site" / "compare"
            / "archive__FAM_A__run1__vs__current__FAM_B__run1"
            / "index.html").read_text(encoding="utf-8")
    assert "archive/FAM_A/run1" in page
    assert "Diff summary (diff_summary.txt, verbatim)" in page
    # equal code stamps (the fixture default) render NO code-delta
    # line — the line is the differ-case's alone
    assert "rode different code" not in page
    landing = (out_tree / "site" / "index.html").read_text(encoding="utf-8")
    assert "Recorded pairs (catalog compare)" in landing
    # The TWO-HOMES contract: the rule is written on
    # the landing's Comparisons section, the family decks are indexed
    # as light link lines (0 here: both synthetic families are
    # single-member skips whose honest notes live on their family
    # pages), and the counts line pluralizes
    assert "Two homes" in landing
    assert ("If you chose the pair, it's here; if the family made it "
            "for you, it's there.") in landing
    assert 'href="comparisons/' not in landing   # no decks to index
    assert "0 family decks · 1 recorded pair" in landing
    fam_pg = (out_tree / "site" / "archive" / "FAM_A" / "index.html"
              ).read_text(encoding="utf-8")
    assert "<h2>Family A/B comparison</h2>" in fam_pg
    assert "not generated:" in fam_pg
    # backlinks from BOTH member run pages — the pair's "here" half
    pair_href = ('href="../../../compare/archive__FAM_A__run1__vs__'
                 'current__FAM_B__run1/index.html"')
    for side in ("archive/FAM_A/run1", "current/FAM_B/run1"):
        rp = (out_tree / "site").joinpath(
            *side.split("/"), "index.html").read_text(encoding="utf-8")
        assert pair_href in rp, side
        assert "recorded A/B comparison vs" in rp
    # the switch section's landing line carries the LIVE counts (the
    # artifact's own numbers, pluralized) and the switch page states
    # its every-cataloged-run scope
    ss = json.loads((out_tree / "switchsets.json").read_text(encoding="utf-8"))
    sc = ss["counts"]
    n_sw, n_r = sc["distinct_switches_set"], sc["runs"]
    assert (f"{n_sw} " + ("switch" if n_sw == 1 else "switches")
            + f" over {n_r} " + ("run" if n_r == 1 else "runs")
            + ",") in landing
    sw_pg = (out_tree / "site" / "switches" / "index.html"
             ).read_text(encoding="utf-8")
    assert "One ledger over every cataloged run" in sw_pg
    index = json.loads((out_tree / "index.json").read_text(encoding="utf-8"))
    assert index["recorded_comparisons"][0]["deck"].endswith("__diff")

    # --remove drops it; the next build leaves no ghost page
    assert cli.main(["catalog", "compare", "--remove",
                     "archive/FAM_A/run1", "current/FAM_B/run1"]) == 0
    capfd.readouterr()
    assert cli.main(["catalog", "build", "--catalog", str(cat)]) == 0
    out = capfd.readouterr().out
    assert "0 recorded-pair page" in out
    assert not (out_tree / "site" / "compare").exists()


def test_compare_pair_page_names_the_code_delta(
        checkout_factory, tmp_path: Path, monkeypatch, capfd) -> None:
    """The pair page's CODE-DELTA line: when the two
    legs' fort.44 git stamps differ, the page names both stamps and
    states the deltas include the code's contribution — the recorded
    pair compares two code states."""
    monkeypatch.setenv(floor.REPOS_ENV, str(checkout_factory()))
    monkeypatch.setattr(Path, "home", lambda: _home(tmp_path))
    monkeypatch.chdir(tmp_path)
    cat = _catalog_copy(tmp_path)
    arch, curr = tmp_path / "archive", tmp_path / "current"
    # distinct deck SIZES: the two legs differ only in a same-length
    # hex stamp, and on coarse-mtime filesystems their stat
    # fingerprints would coincide whenever the writes land in one mtime
    # bucket, so one leg's cached analysis (and its code stamp) would
    # serve both and the delta line would vanish.  The note must change
    # the SIZE, not just the text: equal-length notes still collide.
    _write_state_run(arch / "FAM_A", "run1",
                     git="codehashaaaa0000000000000000000000000")
    _write_state_run(curr / "FAM_B", "run1",
                     git="codehashbbbb0000000000000000000000000",
                     deck_note=" (current leg)")
    assert cli.main(["catalog", "add", str(arch)]) == 0
    assert cli.main(["catalog", "add", str(curr)]) == 0
    assert cli.main(["catalog", "compare",
                     "archive/FAM_A/run1", "current/FAM_B/run1",
                     "--no-build"]) == 0
    capfd.readouterr()
    assert cli.main(["catalog", "build", "--catalog", str(cat)]) == 0
    capfd.readouterr()
    out_tree = _share_out(_home(tmp_path))
    page = (out_tree / "site" / "compare"
            / "archive__FAM_A__run1__vs__current__FAM_B__run1"
            / "index.html").read_text(encoding="utf-8")
    assert "the legs rode different code" in page
    assert "codehashaaaa0000000000000000000000000" in page
    assert "codehashbbbb0000000000000000000000000" in page


def test_recorded_pairs_merge_the_reference_set(tmp_path: Path) -> None:
    """The recorded-pair list every build decks and inventories: the
    user's own pairs first, the reference set's committed pair after
    (marked), --examples-only keeping the reference pair alone, and no
    standing examples group dropping it."""
    import build_diff_decks
    path = src.sources_path(_home(tmp_path))
    src.add_comparison(path, "alpha/FAM/run1", "beta/FAM/run1")
    ex_ok = [{"slug": "example-runs", "status": "ok"}]
    pairs = build_diff_decks.recorded_pairs(path, ex_ok)
    assert pairs[0] == {"a": "alpha/FAM/run1", "b": "beta/FAM/run1"}
    assert len(pairs) == 2 and pairs[1].get("reference") is True \
        and pairs[1]["a"].startswith("example-runs/")
    only_ref = build_diff_decks.recorded_pairs(
        path, ex_ok, examples_only=True)
    assert only_ref == [pairs[1]]
    no_ex = build_diff_decks.recorded_pairs(
        path, [{"slug": "alpha", "status": "ok"}])
    assert no_ex == [pairs[0]]
    # a sick examples group is no standing reference set either
    assert build_diff_decks.recorded_pairs(
        path, [{"slug": "example-runs", "status": "absent"}]) == [pairs[0]]


def test_reference_pair_drops_silently_on_a_partial_reference_set(
        checkout_factory, tmp_path: Path, monkeypatch, capfd) -> None:
    """An examples group that stands without the reference pair's runs
    (a synthetic or partial reference set) drops the committed pair
    QUIETLY — never a named skip for content the user never chose."""
    repos = checkout_factory()
    examples = repos / "SOLPS-ITER" / "runs" / "examples"
    _write_state_run(examples / "FAM_EX", "run0")
    monkeypatch.setenv(floor.REPOS_ENV, str(repos))
    monkeypatch.setattr(Path, "home", lambda: _home(tmp_path))
    monkeypatch.chdir(tmp_path)
    cat = _catalog_copy(tmp_path)
    assert cli.main(["catalog", "build", "--catalog", str(cat)]) == 0
    res = capfd.readouterr()
    assert "ITER_2588_drifts__run_with_drifts" not in res.out
    index = json.loads((_share_out(_home(tmp_path)) / "index.json")
                       .read_text(encoding="utf-8"))
    assert index["recorded_comparisons"] == []
    landing = (_share_out(_home(tmp_path)) / "site" / "index.html"
               ).read_text(encoding="utf-8")
    assert "no group provides a run named example-runs/ITER_2588" \
        not in landing


def test_compare_names_its_skips(
        checkout_factory, tmp_path: Path, monkeypatch, capfd) -> None:
    """A comparison naming a run no group provides, and a grid
    mismatch: both named skips in the build output and the index —
    never a failed build."""
    monkeypatch.setenv(floor.REPOS_ENV, str(checkout_factory()))
    monkeypatch.setattr(Path, "home", lambda: _home(tmp_path))
    monkeypatch.chdir(tmp_path)
    cat = _catalog_copy(tmp_path)
    arch = tmp_path / "archive"
    _write_state_run(arch / "FAM_A", "run1")
    _write_state_run(arch / "FAM_G", "run_big", nx=8)   # different grid
    assert cli.main(["catalog", "add", str(arch)]) == 0
    capfd.readouterr()
    assert cli.main(["catalog", "compare", "archive/FAM_A/run1",
                     "nowhere/FAM/run1", "--no-build"]) == 0
    assert cli.main(["catalog", "compare", "archive/FAM_A/run1",
                     "archive/FAM_G/run_big", "--no-build"]) == 0
    capfd.readouterr()

    rc = cli.main(["catalog", "build", "--catalog", str(cat)])
    res = capfd.readouterr()
    assert rc == 0, res.err + res.out
    out = res.out
    assert "no group provides a run named nowhere/FAM/run1" in out
    assert "grid (6, 8) != (10, 8)" in out
    index = json.loads((_share_out(_home(tmp_path)) / "index.json")
                       .read_text(encoding="utf-8"))
    skips = {c["a"] + c["b"]: c["skipped"]
             for c in index["recorded_comparisons"] if c.get("skipped")}
    assert "no group provides" in skips["archive/FAM_A/run1nowhere/FAM/run1"]
    assert "grid" in skips["archive/FAM_A/run1archive/FAM_G/run_big"]
    landing = (_share_out(_home(tmp_path)) / "site" / "index.html") \
        .read_text(encoding="utf-8")
    assert "no group provides a run named nowhere/FAM/run1" in landing


def test_recorded_pairs_dedupes_the_reference_pair(tmp_path: Path) -> None:
    """Recording the reference set's own pair yourself decks ONE deck,
    not two: the merge drops the identical reference entry (the user's
    record wins; the manual pass's site-stage crash — the deck stage
    generated twice and the site died on the second mkdir)."""
    import build_diff_decks
    path = src.sources_path(_home(tmp_path))
    ex_ok = [{"slug": "example-runs", "status": "ok"}]
    ref = build_diff_decks.recorded_pairs(path, ex_ok,
                                          examples_only=True)[0]
    src.add_comparison(path, ref["a"], ref["b"])
    assert build_diff_decks.recorded_pairs(path, ex_ok) == [
        {"a": ref["a"], "b": ref["b"]}]
    # either order records the same pair (add_comparison's own rule)
    src.remove_comparison(path, ref["a"], ref["b"])
    src.add_comparison(path, ref["b"], ref["a"])
    assert build_diff_decks.recorded_pairs(path, ex_ok) == [
        {"a": ref["b"], "b": ref["a"]}]


# --------------------------------------- the field shape: paths + the tree

def test_compare_refuses_filesystem_paths(
        tmp_path: Path, monkeypatch, capfd) -> None:
    """The field poisoning shape: a folder path was once recorded as
    a run name and no build could ever resolve it.  Every path-shaped
    selector (existing, absolute, or relative-prefix) is refused with
    the two-step remedy; nothing is recorded."""
    monkeypatch.setattr(Path, "home", lambda: _home(tmp_path))
    monkeypatch.chdir(tmp_path)
    run = tmp_path / "iter" / "2496" / "run5"
    run.mkdir(parents=True)
    bad_pairs = (
        (str(run), "alpha/FAM/run2"),
        (str(tmp_path / "no" / "such" / "dir"), "alpha/FAM/run2"),
        ("./iter/2496/run5", "alpha/FAM/run2"),
    )
    for a, b in bad_pairs:
        rc = cli.main(["catalog", "compare", a, b, "--no-build"])
        captured = capfd.readouterr()
        assert rc == 2, (a, captured.err)
        assert "looks like a filesystem path" in captured.err
        assert "catalog add" in captured.err
    assert src.load(src.sources_path())["comparisons"] == []


def test_compare_records_nothing_when_the_tree_cannot_be_found(
        checkout_factory, tmp_path: Path, monkeypatch, capfd) -> None:
    """The ordering rule: the builders tree resolves BEFORE anything
    is recorded.  A compare that would build refuses on the missing
    tree with the plain-language remedy and leaves zero comparisons
    behind (the field shape left a recorded path plus a failed
    build)."""
    monkeypatch.setenv(floor.REPOS_ENV, str(checkout_factory()))
    monkeypatch.setattr(Path, "home", lambda: _home(tmp_path))
    monkeypatch.chdir(tmp_path)      # no catalog tree anywhere near
    with pytest.raises(SystemExit) as ei:
        cli.main(["catalog", "compare", "a/FAM/run1", "b/FAM/run1"])
    assert ei.value.code == 2
    captured = capfd.readouterr()
    assert "catalog tree not found" in captured.err
    assert "repository clone" in captured.err
    assert "'solps-reader setup' once" in captured.err
    assert src.load(src.sources_path())["comparisons"] == []


def test_setup_records_the_tree_and_the_ladder_follows(
        checkout_factory, tmp_path: Path, monkeypatch, capfd) -> None:
    """Setup, run once from the package folder, records the builders
    tree under the catalog home; the tree ladder then resolves it
    from an unrelated directory (the recorded rung)."""
    import argparse
    monkeypatch.setenv(floor.REPOS_ENV, str(checkout_factory()))
    monkeypatch.setattr(Path, "home", lambda: _home(tmp_path))
    pkg = tmp_path / "pkg"
    (pkg / "catalog").mkdir(parents=True)
    (pkg / "catalog" / "build_catalog.py").write_text("", encoding="utf-8")
    monkeypatch.chdir(pkg)

    assert cli.main(["setup"]) == 0
    out = capfd.readouterr().out
    assert "catalog builders recorded" in out
    record = src.catalog_root() / "catalog-tree"
    assert record.is_file()
    # the first step that holds the builders wins: beside this install
    # (an editable install records the real checkout), else beside the
    # folder pip installed the package from (a plain install records the
    # clone it was installed from), else under the launch directory
    here_tree = Path(cli.__file__).resolve().parents[2] / "catalog"
    installed_from = src.install_folder()
    beside_install = installed_from / "catalog" if installed_from else None
    if (here_tree / "build_catalog.py").is_file():
        expected = here_tree
    elif (beside_install is not None
          and (beside_install / "build_catalog.py").is_file()):
        expected = beside_install
    else:
        expected = pkg / "catalog"
    assert Path(record.read_text(encoding="utf-8").strip()) == expected.resolve()

    # from an unrelated directory the recorded rung resolves the tree
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        src, "recorded_tree", lambda: (pkg / "catalog").resolve())
    tree = cli._catalog_tree(argparse.ArgumentParser(), None)
    assert tree == (pkg / "catalog").resolve()


def test_setup_records_the_tree_beside_the_install_folder(
        checkout_factory, tmp_path: Path, monkeypatch, capfd) -> None:
    """Setup, started from the clone root as every quick start writes
    it (a folder that holds no builders), records the builders tree
    when pip installed the package from a folder that holds them: a
    plain install copies the package and leaves the builders in that
    folder."""
    monkeypatch.setenv(floor.REPOS_ENV, str(checkout_factory()))
    monkeypatch.setattr(Path, "home", lambda: _home(tmp_path))
    # a plain install: no builders stand beside the installed package
    monkeypatch.setattr(cli, "__file__", str(
        tmp_path / "site-packages" / "solps_reader" / "cli.py"))
    pkg = tmp_path / "pkg"
    (pkg / "catalog").mkdir(parents=True)
    (pkg / "catalog" / "build_catalog.py").write_text("", encoding="utf-8")
    monkeypatch.setattr(src, "install_folder", lambda: pkg, raising=False)
    clone_root = tmp_path / "clone-root"
    clone_root.mkdir()
    monkeypatch.chdir(clone_root)

    assert cli.main(["setup"]) == 0
    out = capfd.readouterr().out
    assert "catalog builders recorded" in out
    assert "pip installed this package from" in out
    record = src.catalog_root() / "catalog-tree"
    assert Path(record.read_text(encoding="utf-8").strip()) == (
        pkg / "catalog").resolve()


def test_setup_records_the_tree_inside_the_checkout_for_a_wheel_install(
        checkout_factory, tmp_path: Path, monkeypatch, capfd) -> None:
    """A wheel install has no builders beside site-packages and no
    dir_info in direct_url.json: setup records tools/solps-reader/catalog
    inside the SOLPS-ITER checkout it just verified."""
    repos_root = checkout_factory()
    iter_path = repos_root / "SOLPS-ITER"
    checkout_cat = iter_path / "tools" / "solps-reader" / "catalog"
    checkout_cat.mkdir(parents=True)
    (checkout_cat / "build_catalog.py").write_text("", encoding="utf-8")
    monkeypatch.setenv(floor.REPOS_ENV, str(repos_root))
    monkeypatch.setattr(Path, "home", lambda: _home(tmp_path))
    monkeypatch.setattr(cli, "__file__", str(
        tmp_path / "site-packages" / "solps_reader" / "cli.py"))
    monkeypatch.setattr(src, "install_folder", lambda: None, raising=False)
    monkeypatch.chdir(iter_path)

    assert cli.main(["setup"]) == 0
    out = capfd.readouterr().out
    assert "catalog builders recorded" in out
    record = src.catalog_root() / "catalog-tree"
    assert record.is_file()
    assert Path(record.read_text(encoding="utf-8").strip()) == (
        checkout_cat.resolve())


def test_setup_records_custom_named_checkout_for_discovery_from_elsewhere(
        checkout_factory, tmp_path: Path, monkeypatch) -> None:
    """solps-reader setup records report.iter_path so a clone named other
    than SOLPS-ITER is found from any other working directory."""
    repos_root = checkout_factory()
    custom_iter = repos_root / "checkout-ro"
    (repos_root / "SOLPS-ITER").rename(custom_iter)
    home = _home(tmp_path)
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.delenv(floor.REPOS_ENV, raising=False)
    monkeypatch.delenv("SOLPSTOP", raising=False)
    monkeypatch.chdir(custom_iter)

    assert cli.main(["setup", str(custom_iter)]) == 0
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    r, i, _via = floor.discover(env={}, cwd=elsewhere, home=home)
    assert i == custom_iter.resolve()
    assert r == repos_root.resolve()


def test_home_flag_moves_examples_lookup_and_builder_env(
        tmp_path: Path, monkeypatch) -> None:
    """--home moves runs_source.resolve_examples ahead of the default
    share and exports SOLPS_READER_HOME to builder subprocesses."""
    import importlib.util
    cat = Path(__file__).resolve().parents[1] / "catalog"
    spec = importlib.util.spec_from_file_location(
        "runs_source_test", cat / "runs_source.py")
    runs_source = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runs_source)

    home = _home(tmp_path)
    custom = tmp_path / "custom-home"
    (home / ".local" / "share" / "solps_reader" / "runs" / "examples").mkdir(
        parents=True)
    (custom / "runs" / "examples").mkdir(parents=True)

    src.set_catalog_root(custom)
    try:
        found, via = runs_source.resolve_examples(env={}, home=home)
        assert found == custom / "runs" / "examples"
        assert "--home" in via
        env = src.builder_env()
        assert env is not None
        assert env[src.CATALOG_HOME_ENV] == str(custom)
    finally:
        src.set_catalog_root(None)


def test_setup_home_and_recorded_tree_fallback(
        checkout_factory, tmp_path: Path, monkeypatch) -> None:
    """setup --home records repos-root and catalog-tree under the given
    root even when HOME is read-only, and recorded_tree falls back to
    the default share when a redirected home holds no catalog-tree."""
    import os
    import subprocess
    repos_root = checkout_factory()
    iter_path = repos_root / "SOLPS-ITER"
    checkout_cat = iter_path / "tools" / "solps-reader" / "catalog"
    checkout_cat.mkdir(parents=True)
    (checkout_cat / "build_catalog.py").write_text("", encoding="utf-8")

    home = _home(tmp_path)
    ro_share = home / ".local" / "share" / "solps_reader"
    ro_share.mkdir(parents=True)
    custom = tmp_path / "redirected"
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.delenv(floor.REPOS_ENV, raising=False)
    monkeypatch.delenv("SOLPSTOP", raising=False)
    monkeypatch.setattr(cli, "__file__", str(
        tmp_path / "site-packages" / "solps_reader" / "cli.py"))
    monkeypatch.setattr(src, "install_folder", lambda: None, raising=False)
    monkeypatch.chdir(iter_path)

    ro_share.chmod(0o555)
    try:
        assert cli.main(["setup", "--home", str(custom), str(iter_path)]) == 0
        assert (custom / "repos-root").is_file()
        assert (custom / "catalog-tree").is_file()
        assert not (ro_share / "repos-root").exists()
        # With SOLPS_READER_HOME set and cwd outside the checkout, floor
        # reads the recorded repos-root from the redirected home.
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        monkeypatch.chdir(elsewhere)
        monkeypatch.setenv(src.CATALOG_HOME_ENV, str(custom))
        report = floor.check_floor(share=src.floor_share())
        assert report.ok
        assert report.iter_path == iter_path.resolve()
    finally:
        ro_share.chmod(0o755)

    # recorded_tree fallback: record in default share, redirect to empty home
    default_cat = home / ".local" / "share" / "solps_reader" / "catalog"
    default_cat.mkdir(parents=True, exist_ok=True)
    (default_cat / "catalog-tree").write_text(
        str(checkout_cat.resolve()) + "\n", encoding="utf-8")
    empty_redirect = tmp_path / "empty-redirect"
    empty_redirect.mkdir()
    src_root = str(Path(__file__).resolve().parents[1] / "src")
    proc = subprocess.run(
        [sys.executable, "-B", "-c",
         "from solps_reader import catalog_sources as s; "
         f"s.set_catalog_root({str(empty_redirect)!r}); "
         "t = s.recorded_tree(); "
         "print(t if t else 'NONE')"],
        env={"HOME": str(home), "PYTHONPATH": src_root,
             "PYTHONDONTWRITEBYTECODE": "1", "PATH": os.environ.get("PATH", "")},
        capture_output=True, text=True, check=True)
    assert Path(proc.stdout.strip()) == checkout_cat.resolve()


# ------------------------------------- the state diff command's first line

def test_state_diff_first_line_prints_names_or_paths(
        checkout_factory, tmp_path: Path, monkeypatch) -> None:
    """The summary's first line prints the two names given with
    --names, and the two paths as given without them."""
    monkeypatch.setenv(floor.REPOS_ENV, str(checkout_factory()))
    _write_state_run(tmp_path / "FAM", "run_a", te=100.0)
    _write_state_run(tmp_path / "FAM", "run_b", te=110.0)
    a = tmp_path / "FAM" / "run_a" / "b2fstate"
    b = tmp_path / "FAM" / "run_b" / "b2fstate"
    for out, extra, first in (
            (tmp_path / "deck_paths", [],
             f"state diff: A {a} -> B {b}"),
            (tmp_path / "deck_names", ["--names", "FAM/run_a", "FAM/run_b"],
             "state diff: A FAM/run_a -> B FAM/run_b")):
        assert cli.main(["state", "diff", str(a), str(b), *extra,
                         "-o", str(out)]) == 0
        assert (out / "diff_summary.txt").read_text(
            encoding="utf-8").splitlines()[0] == first


def test_diff_figure_and_nc_summary_filter_non_finite_values() -> None:
    """_diff_figure ignores NaN/Inf cells when computing color limits, and
    _minmax_cells never prints raw nan."""
    import io
    from types import SimpleNamespace
    import numpy as np

    a = np.full((4, 3), 10.0)
    b = np.full((4, 3), 12.0)
    a[1, 1] = np.nan
    b[0, 2] = np.inf
    fig = cli._diff_figure(
        "te", "eV", a, b, title_a="A", title_b="B",
        gmtry=None, nx=4, ny=3, annotation="test")
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    assert buf.getvalue()[:8] == b"\x89PNG\r\n\x1a\n"
    assert fig.axes[0].collections[0].get_clim() == (10.0, 12.0)
    assert fig.axes[2].collections[0].get_clim() == (-2.0, 2.0)

    mixed = SimpleNamespace(data=np.array([1.0, np.nan, 3.0]))
    cells = cli._minmax_cells(mixed)
    assert "nan" not in cells.lower()
    assert "1.000000e+00" in cells and "3.000000e+00" in cells

    all_nan = SimpleNamespace(data=np.array([np.nan, np.inf]))
    assert "non-finite" in cli._minmax_cells(all_nan)


def test_wall_figure_low_flux_axis_never_inverts(tmp_path: Path, monkeypatch) -> None:
    """A low-flux wall tally (< 1e20 s-1) gets a positive ascending log
    axis starting at min(val)*0.3 instead of inverting against 1e20."""
    import importlib.util
    from types import SimpleNamespace
    import numpy as np

    cat = Path(__file__).resolve().parents[1] / "catalog"
    monkeypatch.syspath_prepend(str(cat))
    spec = importlib.util.spec_from_file_location(
        "build_wall_figure_test", cat / "build_wall_figure.py")
    bwf = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bwf)

    nsts = len(bwf.ITER_SURFACES)
    nw = 1 + nsts
    wldpp = np.zeros((nw, 1))
    wldpp[1:, 0] = 1e18
    wldpp[2, 0] = 5e18
    fake_wall = SimpleNamespace(
        nlim=1, nsts=nsts,
        wldpp=wldpp, wldpa=None, wldpm=None,
        wldpeb=np.full((nw, 1), 1e2),
        wlarea=np.full(nw, 2.0),
        isrftype=np.full(nw, 1),
        poly=None,
    )
    monkeypatch.setattr(bwf, "read_ft44", lambda p: SimpleNamespace(wall=fake_wall))
    fig = bwf.make_figure(tmp_path, "LOWFLUX", fort30=None)
    xlo, xhi = fig.axes[1].get_xlim()
    assert 0 < xlo < 1e18 < xhi
    assert abs(xlo - 3e17) < 1e14
