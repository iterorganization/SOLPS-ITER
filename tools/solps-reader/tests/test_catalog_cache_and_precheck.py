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


def _write_min_b2fstate(path: Path, nx: int = 2, ny: int = 2, ns: int = 1) -> None:
    def hdr(t: str, c: int, n: str) -> str:
        return f"{'*cf:':<8}{t:<8}{c:>12}    {n}\n"

    lines = [
        "VERSION03.000.000\n",
        hdr("int", 3, "nx,ny,ns"),
        f" {nx} {ny} {ns}\n",
        hdr("char", 6, "label"),
        " synth\n",
        hdr("real", ns, "zamin"),
        " 0.0\n",
        hdr("real", ns, "zamax"),
        " 0.0\n",
        hdr("real", ns, "zn"),
        " 1.0\n",
        hdr("real", ns, "am"),
        " 2.0\n",
    ]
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
