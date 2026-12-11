"""Catalog analysis-cache precision, header-only state prechecks, and diff-deck caching tests."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pytest
from scipy.io import netcdf_file as NetCDFFile

from solps_reader import state as sr_state

CATALOG = Path(__file__).resolve().parents[1] / "catalog"


def _load_catalog_mod(name: str):
    if str(CATALOG) not in sys.path:
        sys.path.insert(0, str(CATALOG))
    spec = importlib.util.spec_from_file_location(
        f"{name}_e6_test", CATALOG / f"{name}.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _write_min_b2fstate(
    path: Path,
    nx: int = 2,
    ny: int = 2,
    ns: int = 1,
    *,
    include_na: bool = True,
    complete: bool = False,
) -> None:
    def hdr(t: str, c: int, n: str) -> str:
        return f"{'*cf:':<8}{t:<8}{c:>12}    {n}\n"

    lines = [
        "VERSION03.000.000\n",
        hdr("int", 3, "nx,ny,ns"),
        f" {nx} {ny} {ns}\n",
        hdr("char", 6, "label"),
        " synth\n",
        hdr("real", ns, "zamin"),
        " " + " ".join(["0.0"] * ns) + "\n",
        hdr("real", ns, "zamax"),
        " " + " ".join(["0.0"] * ns) + "\n",
        hdr("real", ns, "zn"),
        " " + " ".join(["1.0"] * ns) + "\n",
        hdr("real", ns, "am"),
        " " + " ".join(["2.0"] * ns) + "\n",
    ]
    n2 = (nx + 2) * (ny + 2)
    if complete:
        specs = (
            ("na", n2 * ns), ("ne", n2), ("ua", n2 * ns), ("uadia", 2 * n2 * ns),
            ("te", n2), ("ti", n2), ("po", n2), ("fna", 2 * n2 * ns),
            ("fhe", 2 * n2), ("fhi", 2 * n2), ("fch", 2 * n2),
            ("fch_32", 2 * n2), ("fch_52", 2 * n2), ("kinrgy", n2 * ns),
            ("time", 1), ("fch_p", n2),
        )
        for name, count in specs:
            lines.append(hdr("real", count, name))
            lines.append(" " + " ".join(["1.0"] * count) + "\n")
    elif include_na:
        lines.append(hdr("real", n2 * ns, "na"))
        lines.append(" " + " ".join(["1.0"] * (n2 * ns)) + "\n")
    path.write_text("".join(lines), encoding="ascii")


def _write_min_nc(path: Path) -> None:
    with NetCDFFile(str(path), "w") as nf:
        nf.createDimension("time", None)
        t = nf.createVariable("timesa", "d", ("time",))
        t[:] = np.linspace(0.0, 1.0, 8)
        m = nf.createVariable("tmne", "d", ("time",))
        m[:] = np.full(8, 1.0)


def test_stray_file_reuses_cache_and_nested_family_mesh_invalidates(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bm = _load_catalog_mod("build_manifests")
    root = tmp_path / "runs"
    nested = root / "FAM" / "sub" / "run1"
    nested.mkdir(parents=True)
    _write_min_nc(nested / "b2time.nc")
    base = root / "FAM" / "baserun"
    base.mkdir(parents=True)
    mesh = base / "fort.30"
    mesh.write_text("mesh v1\n", encoding="ascii")

    cache_dir = tmp_path / "cache"
    out = tmp_path / "out"
    argv = [
        "--runs", str(root), "--no-examples",
        "--out", str(out), "--cache", str(cache_dir),
    ]
    assert bm.run(argv) in (0, None)
    assert "0 reused, 1 computed" in capsys.readouterr().out

    # Adding stray editor files inside the run or baserun keeps the cache warm.
    (nested / ".notes.swp").write_text("swap", encoding="ascii")
    (base / "b2plot.ps").write_text("plot", encoding="ascii")
    assert bm.run(argv) in (0, None)
    assert "1 reused, 0 computed" in capsys.readouterr().out

    # Editing the family's baserun/fort.30 invalidates the nested run's cache.
    mesh.write_text("mesh v2 updated\n", encoding="ascii")
    assert bm.run(argv) in (0, None)
    assert "0 reused, 1 computed" in capsys.readouterr().out


def test_family_diff_pairs_and_precheck_read_headers_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bm = _load_catalog_mod("build_manifests")
    bd = _load_catalog_mod("build_diff_decks")

    root = tmp_path / "runs"
    for member in ("run_a", "run_b"):
        d = root / "FAM" / member
        d.mkdir(parents=True)
        _write_min_b2fstate(d / "b2fstate")

    full_calls = 0
    header_calls = 0
    orig_header = sr_state.read_b2fstate_header

    def forbidden_full(*_a, **_k):
        nonlocal full_calls
        full_calls += 1
        raise AssertionError("full read_b2fstate must not be called for prechecks")

    def counted_header(*a, **k):
        nonlocal header_calls
        header_calls += 1
        return orig_header(*a, **k)

    monkeypatch.setattr(sr_state, "read_b2fstate", forbidden_full)
    monkeypatch.setattr(sr_state, "read_b2fstate_header", counted_header)
    monkeypatch.setattr(bm, "read_b2fstate_header", counted_header)

    pairs = bm.family_diff_pairs(root)
    assert pairs == [("FAM", ["FAM/run_a", "FAM/run_b"], 2, [])]
    assert bd._precheck(
        root / "FAM" / "run_a" / "b2fstate",
        root / "FAM" / "run_b" / "b2fstate",
    ) is None
    assert full_calls == 0
    assert header_calls == 4


def test_diff_deck_reuses_unchanged_outputs_and_repaints_on_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bd = _load_catalog_mod("build_diff_decks")
    a = tmp_path / "a" / "b2fstate"
    b = tmp_path / "b" / "b2fstate"
    a.parent.mkdir()
    b.parent.mkdir()
    _write_min_b2fstate(a)
    _write_min_b2fstate(b)
    out = tmp_path / "out" / "figures" / "grp__FAM__diff"
    cache_dir = tmp_path / "cache"

    calls = 0

    def fake_cli(argv: list[str]) -> int:
        nonlocal calls
        calls += 1
        out_dir = Path(argv[argv.index("-o") + 1])
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "diff_summary.txt").write_text(f"call {calls}\n", encoding="utf-8")
        (out_dir / "te.png").write_bytes(b"PNG-DATA")
        return 0

    monkeypatch.setattr(bd, "solps_reader_cli", fake_cli)

    assert bd._deck(a, b, out, "grp/FAM/a", "grp/FAM/b", cache_dir=cache_dir) == 0
    assert calls == 1
    # No cache files leak into out/figures/<pair>__diff
    assert sorted(p.name for p in out.iterdir()) == ["diff_summary.txt", "te.png"]

    # Second warm run reuses without calling CLI again.
    assert bd._deck(a, b, out, "grp/FAM/a", "grp/FAM/b", cache_dir=cache_dir) == 0
    assert calls == 1

    # Modifying one state file triggers a fresh repaint.
    b.write_text(b.read_text(encoding="ascii") + "\n", encoding="ascii")
    assert bd._deck(a, b, out, "grp/FAM/a", "grp/FAM/b", cache_dir=cache_dir) == 0
    assert calls == 2

    # Bumping DECK_FORMAT_VERSION invalidates the cache without changing __version__.
    monkeypatch.setattr(bd, "DECK_FORMAT_VERSION", bd.DECK_FORMAT_VERSION + 1)
    assert bd._deck(a, b, out, "grp/FAM/a", "grp/FAM/b", cache_dir=cache_dir) == 0
    assert calls == 3


def test_header_only_b2fstate_reports_failed_run_not_unknown_version(
    tmp_path: Path,
) -> None:
    from solps_reader.unknown_format import NEWER_READER

    p = tmp_path / "b2fstate"
    _write_min_b2fstate(p, include_na=False)

    # Default header-only read (used for sibling dims) still succeeds.
    hdr = sr_state.read_b2fstate_header(p)
    assert (hdr.nx, hdr.ny, hdr.ns) == (2, 2, 1)

    # Solution-required precheck rejects a crashed header-only file without
    # parsing any arrays.
    with pytest.raises(sr_state.B2fstateFormatError) as exc_hdr:
        sr_state.read_b2fstate_header(p, require_data=True)
    assert "no solution data" in str(exc_hdr.value)
    assert "'na'" in str(exc_hdr.value)
    assert NEWER_READER not in str(exc_hdr.value)

    # Full read also reports an incomplete/failed run, not an unknown version.
    with pytest.raises(sr_state.B2fstateFormatError) as exc_full:
        sr_state.read_b2fstate(p)
    assert "no solution data" in str(exc_full.value)
    assert "'na'" in str(exc_full.value)
    assert NEWER_READER not in str(exc_full.value)


def test_header_only_b2fstate_skipped_and_healthy_siblings_still_pair(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bm = _load_catalog_mod("build_manifests")
    bd = _load_catalog_mod("build_diff_decks")

    root = tmp_path / "iter"
    # Crashed run sorts alphabetically before the healthy runs (field shape).
    for member, opts in (
        ("a_crashed", {"include_na": False}),
        ("b_good", {"complete": True}),
        ("c_good", {"complete": True}),
    ):
        d = root / "2171" / member
        d.mkdir(parents=True)
        _write_min_b2fstate(d / "b2fstate", nx=1, ny=1, ns=1, **opts)

    pairs = bm.family_diff_pairs(root)
    assert len(pairs) == 1
    fam, pair, n_ok, failures = pairs[0]
    assert fam == "2171"
    assert pair == ["2171/b_good", "2171/c_good"]
    assert n_ok == 2
    assert len(failures) == 1
    assert failures[0][0] == "2171/a_crashed"
    assert "no solution data" in failures[0][1]

    why = bd._precheck(
        root / "2171" / "a_crashed" / "b2fstate",
        root / "2171" / "b_good" / "b2fstate",
    )
    assert why is not None and "no solution data" in why

    out = tmp_path / "out"
    rc = bd.main(["--runs", str(root), "--no-examples", "--out", str(out)])
    captured = capsys.readouterr()
    assert rc == 0
    assert "warning: iter/2171/a_crashed: skipping b2fstate" in captured.err
    assert "no solution data" in captured.err
    assert (out / "figures" / "iter__2171__diff" / "diff_summary.txt").is_file()


def test_header_only_b2fstate_sole_partner_skips_family_cleanly(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bd = _load_catalog_mod("build_diff_decks")

    root = tmp_path / "iter"
    for member, opts in (
        ("CX_reactions_test", {"include_na": False}),
        ("convert", {"complete": True}),
    ):
        d = root / "2171" / member
        d.mkdir(parents=True)
        _write_min_b2fstate(d / "b2fstate", nx=1, ny=1, ns=1, **opts)

    out = tmp_path / "out"
    rc = bd.main(["--runs", str(root), "--no-examples", "--out", str(out)])
    captured = capsys.readouterr()
    assert rc == 0
    assert "warning: iter/2171/CX_reactions_test: skipping b2fstate" in captured.err
    assert "skip iter/2171:" in captured.out
    assert not (out / "figures" / "iter__2171__diff").exists()


def test_mid_file_truncated_b2fstate_skips_diff_deck_without_aborting(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bd = _load_catalog_mod("build_diff_decks")

    root = tmp_path / "iter"
    # Truncated after 'na' header: passes header+na precheck, fails full read.
    for member, opts in (
        ("trunc", {"include_na": True, "complete": False}),
        ("good", {"complete": True}),
    ):
        d = root / "2171" / member
        d.mkdir(parents=True)
        _write_min_b2fstate(d / "b2fstate", nx=1, ny=1, ns=1, **opts)

    out = tmp_path / "out"
    rc = bd.main(["--runs", str(root), "--no-examples", "--out", str(out)])
    captured = capsys.readouterr()
    assert rc == 0
    assert "warning: iter/2171: skipping diff deck" in captured.err
    assert not (out / "figures" / "iter__2171__diff").exists()


def test_run_in_progress_parses_solps_status_lifecycle(tmp_path: Path) -> None:
    bm = _load_catalog_mod("build_manifests")

    d = tmp_path / "run"
    d.mkdir()
    assert bm.run_in_progress(d) is None

    st = d / ".status"
    st.write_text("\n  \n", encoding="ascii")
    assert bm.run_in_progress(d) is None

    for active in (
        "Submitted at Mon Dec 7 09:00:00 CET 2026",
        "Submitted at Mon\nUsing SOLPSTOP = /home/ITER/bonninx/SOLPS-ITER",
        "Submitted at Mon\nStarted on 98dci4-clu-5016.iter.org at Mon Dec 7 09:01:00 CET 2026",
        "Resubmitting inside the loop at Mon Dec 7 09:05:00 CET 2026",
    ):
        st.write_text(active + "\n", encoding="ascii")
        expected = active.splitlines()[-1]
        assert bm.run_in_progress(d) == expected

    for terminal in (
        "Started on node at Mon\nFinished on node at Mon Dec 7 10:00:00 CET 2026",
        "Started on node at Mon\nrun KAPUTT at Mon Dec 7 09:30:00 CET 2026",
        "Started on node at Mon\nBreaking the loop by .quit at Mon",
    ):
        st.write_text(terminal + "\n", encoding="ascii")
        assert bm.run_in_progress(d) is None


def test_ongoing_run_header_only_b2fstate_recognized_and_cache_updates(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    import json

    bm = _load_catalog_mod("build_manifests")
    bd = _load_catalog_mod("build_diff_decks")

    root = tmp_path / "iter"
    running = root / "2171" / "a_running"
    running.mkdir(parents=True)
    _write_min_b2fstate(running / "b2fstate", nx=1, ny=1, ns=1, include_na=False)
    (running / ".status").write_text(
        "Submitted at Mon Dec 7 09:00:00 CET 2026\n"
        "Started on 98dci4-clu-5016.iter.org at Mon Dec 7 09:00:05 CET 2026\n",
        encoding="ascii",
    )

    for member in ("b_good", "c_good"):
        d = root / "2171" / member
        d.mkdir(parents=True)
        _write_min_b2fstate(d / "b2fstate", nx=1, ny=1, ns=1, complete=True)
        (d / ".status").write_text(
            "Submitted at Mon\nStarted on node at Mon\n"
            "Finished on node at Mon\n",
            encoding="ascii",
        )

    pairs = bm.family_diff_pairs(root)
    assert len(pairs) == 1
    fam, pair, n_ok, failures = pairs[0]
    assert fam == "2171"
    assert pair == ["2171/b_good", "2171/c_good"]
    assert n_ok == 2
    assert len(failures) == 1
    assert failures[0][0] == "2171/a_running"
    assert "run in progress" in failures[0][1]
    assert "Started on 98dci4-clu-5016.iter.org" in failures[0][1]

    why = bd._precheck(running / "b2fstate", root / "2171" / "b_good" / "b2fstate")
    assert why is not None
    assert "run in progress" in why
    assert "Started on 98dci4-clu-5016.iter.org" in why

    out = tmp_path / "out"
    cache_dir = tmp_path / "cache"
    rc = bd.main(["--runs", str(root), "--no-examples", "--out", str(out)])
    captured = capsys.readouterr()
    assert rc == 0
    assert "run in progress" in captured.err
    assert (out / "figures" / "iter__2171__diff" / "diff_summary.txt").is_file()

    # Manifests pass records in_progress and notes it; finished runs stay clean.
    argv = [
        "--runs", str(root), "--no-examples",
        "--out", str(out), "--cache", str(cache_dir),
    ]
    assert bm.run(argv) in (0, None)
    cap_m = capsys.readouterr()
    assert "note: iter/2171/a_running: run appears in progress" in cap_m.out
    m_run = json.loads(
        (out / "manifests" / "runs" / "iter__2171__a_running.json").read_text(
            encoding="utf-8"
        )
    )
    m_good = json.loads(
        (out / "manifests" / "runs" / "iter__2171__b_good.json").read_text(
            encoding="utf-8"
        )
    )
    assert "Started on 98dci4-clu-5016.iter.org" in m_run["in_progress"]
    assert "in_progress" not in m_good

    # When .status transitions to Finished, the cache invalidates and clears in_progress.
    (running / ".status").write_text(
        "Submitted at Mon Dec 7 09:00:00 CET 2026\n"
        "Started on 98dci4-clu-5016.iter.org at Mon Dec 7 09:00:05 CET 2026\n"
        "Finished on 98dci4-clu-5016.iter.org at Mon Dec 7 10:00:00 CET 2026\n",
        encoding="ascii",
    )
    assert bm.run(argv) in (0, None)
    cap_m2 = capsys.readouterr()
    assert "2 reused, 1 computed" in cap_m2.out
    assert "run appears in progress" not in cap_m2.out
    m_run2 = json.loads(
        (out / "manifests" / "runs" / "iter__2171__a_running.json").read_text(
            encoding="utf-8"
        )
    )
    assert "in_progress" not in m_run2
