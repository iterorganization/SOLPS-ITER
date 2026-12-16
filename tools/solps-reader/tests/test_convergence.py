"""Convergence classification, roll-up parity, and strict-JSON tests."""
from __future__ import annotations

import ast
import importlib.util
import json
from pathlib import Path

import numpy as np
import pytest

from solps_reader import cli
from solps_reader.nc import load_nc

CATALOG = Path(__file__).resolve().parents[1] / "catalog"


def _load_build_manifests():
    import sys
    if str(CATALOG) not in sys.path:
        sys.path.insert(0, str(CATALOG))
    spec = importlib.util.spec_from_file_location(
        "build_manifests_test_mod", CATALOG / "build_manifests.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _write_nc(path: Path, times: list[float], traces: dict[str, list[float]]) -> None:
    from scipy.io import netcdf_file as NetCDFFile
    nc = NetCDFFile(str(path), "w")
    nc.createDimension("time", None)
    t = nc.createVariable("timesa", "d", ("time",))
    t[:] = np.array(times, dtype=float)
    for name, vals in traces.items():
        v = nc.createVariable(name, "d", ("time",))
        v[:] = np.array(vals, dtype=float)
    nc.close()


def test_classify_trace_and_drift_for_non_finite_and_short_traces() -> None:
    assert cli._classify_trace(np.array([1.0, float("nan"), 1.0, 1.0, 1.0, 1.0])) == "non-finite"
    assert cli._classify_trace(np.array([1.0, float("inf"), 1.0, 1.0, 1.0, 1.0])) == "non-finite"
    assert cli._classify_trace(np.array([1.0, 2.0])) == "too-short"
    assert cli._classify_trace(np.array([1.0, 2.0, 3.0, 4.0, 5.0])) == "too-short"
    assert cli._classify_trace(np.array([1.0, float("nan")])) == "non-finite"
    # n <= 3 must not overlap head and tail slices to produce 0.0 drift
    assert cli._trace_drift(np.array([1.0, 2.0, 10.0])) > 0.0
    # 6+ finite traces keep the existing plateau/evolving behavior
    assert cli._classify_trace(np.array([1.0] * 8)) == "constant"
    assert cli._classify_trace(np.array([1.0] * 7 + [1.0001])) == "plateaued"
    assert cli._classify_trace(np.linspace(1.0, 10.0, 8)) == "evolving"


def test_nan_trace_is_non_finite_across_all_three_faces_and_valid_json(
        tmp_path: Path) -> None:
    bm = _load_build_manifests()
    nc_path = tmp_path / "b2time.nc"
    _write_nc(nc_path, list(np.linspace(0.0, 1.0, 8)),
              {"tmne": [1.0, 1.0, 1.0, float("nan"), 1.0, 1.0, 1.0, 1.0]})

    block = bm.convergence_block(nc_path)
    assert block["verdict"] == "non-finite", block
    # sparkline replaces NaN with None and strict JSON succeeds
    vals = block["sparklines"]["monitors"]["tmne"]["values"]
    assert None in vals
    dumped = json.dumps(block, allow_nan=False)
    assert "NaN" not in dumped and "Infinity" not in dumped

    # CLI report agrees
    ncf = load_nc(nc_path)
    lines = "\n".join(cli._convergence_lines(ncf, "A"))
    assert "non-finite" in lines
    assert "A: non-finite" in lines

    # MCP tool agrees (skip only if mcp extra not installed)
    mcp_spec = importlib.util.find_spec("mcp")
    if mcp_spec is not None:
        from solps_reader import mcp as sr_mcp
        out = sr_mcp.run_convergence(str(nc_path))
        assert "verdict: non-finite" in out, out


def test_two_step_run_is_too_short_across_all_three_faces(tmp_path: Path) -> None:
    bm = _load_build_manifests()
    nc_path = tmp_path / "b2time.nc"
    _write_nc(nc_path, [0.0, 1.0], {"tmne": [5.0, 1.0]})

    block = bm.convergence_block(nc_path)
    assert block["verdict"] == "too-short", block
    json.dumps(block, allow_nan=False)

    ncf = load_nc(nc_path)
    lines = "\n".join(cli._convergence_lines(ncf, "A"))
    assert "too-short" in lines
    assert "A: too-short" in lines

    if importlib.util.find_spec("mcp") is not None:
        from solps_reader import mcp as sr_mcp
        out = sr_mcp.run_convergence(str(nc_path))
        assert "too-short" in out and "verdict: too-short" in out, out


def test_rising_monitor_stays_active_across_all_three_faces(tmp_path: Path) -> None:
    bm = _load_build_manifests()
    nc_path = tmp_path / "b2time.nc"
    _write_nc(
        nc_path,
        list(np.linspace(0.0, 1.0, 10)),
        {
            "tmne": list(np.linspace(1.0, 10.0, 10)),
            "tmte": [5.0] * 9 + [5.0001],
            "tmti": [8.0] * 9 + [8.0001],
        },
    )

    block = bm.convergence_block(nc_path)
    assert block["verdict"] == "evolving", block
    assert block["time_bases"] == ["timesa"], block
    assert "tmne" in block["active_verdicts"]
    assert "tmne" in block["sparklines"]["monitors"]

    ncf = load_nc(nc_path)
    cli_lines = cli._convergence_lines(ncf, "A")
    assert "A: evolving (2 plateaued, 0 near-plateau, 1 evolving;" in cli_lines[0], cli_lines
    assert any("A: evolving: tmne" in l for l in cli_lines), cli_lines
    assert any("A: time-base: timesa" in l for l in cli_lines), cli_lines

    if importlib.util.find_spec("mcp") is not None:
        from solps_reader import mcp as sr_mcp
        out = sr_mcp.run_convergence(str(nc_path))
        assert "verdict: evolving; 2/3 active monitors plateaued" in out, out


def test_time_base_neighbours_agree_across_faces(tmp_path: Path) -> None:
    bm = _load_build_manifests()

    # 1. Two-step increasing monitor: too-short on all three faces (not static).
    p_short = tmp_path / "short_rising.nc"
    _write_nc(p_short, [0.0, 1.0], {"tmne": [1.0, 2.0]})
    b_short = bm.convergence_block(p_short)
    assert b_short["verdict"] == "too-short" and b_short["time_bases"] == ["timesa"]
    c_short = cli._convergence_lines(load_nc(p_short), "A")
    assert "A: too-short (0 plateaued, 0 near-plateau, 0 evolving, 1 too-short;" in c_short[0]
    if importlib.util.find_spec("mcp") is not None:
        from solps_reader import mcp as sr_mcp
        assert "verdict: too-short" in sr_mcp.run_convergence(str(p_short))

    # 2. Only rising trace is timesa: CLI lead counts active monitors only (0 evolving).
    p_settled = tmp_path / "settled.nc"
    _write_nc(p_settled, list(np.linspace(0.0, 1.0, 10)), {"tmte": [5.0] * 9 + [5.0001]})
    c_settled = cli._convergence_lines(load_nc(p_settled), "A")
    assert "A: plateaued (1 plateaued, 0 near-plateau, 0 evolving;" in c_settled[0], c_settled
    assert not any("A: evolving:" in l for l in c_settled), c_settled
    assert any("A: time-base: timesa" in l for l in c_settled), c_settled

    # 3. Non-monotonic timesa (e.g. reset on restart) is still the time base by name.
    p_reset = tmp_path / "reset_timesa.nc"
    _write_nc(
        p_reset,
        [0.0, 1.0, 2.0, 3.0, 0.5, 4.0, 5.0, 6.0],
        {"tmte": [5.0] * 7 + [5.0001]},
    )
    b_reset = bm.convergence_block(p_reset)
    assert b_reset["verdict"] == "plateaued" and b_reset["time_bases"] == ["timesa"]
    c_reset = cli._convergence_lines(load_nc(p_reset), "A")
    assert "A: plateaued (1 plateaued, 0 near-plateau, 0 evolving;" in c_reset[0]
    if importlib.util.find_spec("mcp") is not None:
        from solps_reader import mcp as sr_mcp
        assert "verdict: plateaued; 1/1 active" in sr_mcp.run_convergence(str(p_reset))

    # 4. File without timesa: CLI and MCP drop nothing; catalog stays loudly KeyError.
    from scipy.io import netcdf_file as NetCDFFile
    p_notime = tmp_path / "no_timesa.nc"
    nc = NetCDFFile(str(p_notime), "w")
    nc.createDimension("time", None)
    v1 = nc.createVariable("tmne", "d", ("time",))
    v1[:] = np.linspace(1.0, 10.0, 10)
    v2 = nc.createVariable("tmte", "d", ("time",))
    v2[:] = np.array([5.0] * 9 + [5.0001])
    nc.close()
    c_nt = cli._convergence_lines(load_nc(p_notime), "A")
    assert "A: evolving (1 plateaued, 0 near-plateau, 1 evolving;" in c_nt[0]
    assert not any("time-base:" in l for l in c_nt)
    if importlib.util.find_spec("mcp") is not None:
        from solps_reader import mcp as sr_mcp
        assert "verdict: evolving; 1/2 active" in sr_mcp.run_convergence(str(p_notime))
    with pytest.raises(KeyError, match="timesa"):
        bm.convergence_block(p_notime)


def test_wall_gate_zero_gold_serializes_without_infinity(
        tmp_path: Path, monkeypatch) -> None:
    bm = _load_build_manifests()
    fam = tmp_path / "FAM"
    run_dir = fam / "run1"
    run_dir.mkdir(parents=True)
    (fam / "baserun").mkdir()
    (fam / "baserun" / "fort.30").write_text("", encoding="utf-8")

    monkeypatch.setattr(
        bm, "read_fort30",
        lambda _p: (None, None, [(0, 0)], bm.ITER_MESH_DIMS[0], bm.ITER_MESH_DIMS[1]))
    monkeypatch.setattr(
        bm, "block3a_wlareas",
        lambda _w: [0.0] + [1.0] * (len(bm.ITER_SURFACES) - 1))
    monkeypatch.setattr(bm, "surface_area", lambda *a, **k: 2.0)

    out = bm.wall_gate_outcome(run_dir, {"blocks": {}}, tmp_path)
    assert out["verdict"] == "fail"
    assert out["surfaces"][0]["rel"] is None
    assert out["worst_rel"] is None
    dumped = json.dumps(out, allow_nan=False)
    assert "Infinity" not in dumped


def test_catalog_json_dumps_enforce_allow_nan_false() -> None:
    for fname in ("build_manifests.py", "build_switchsets.py"):
        src = (CATALOG / fname).read_text(encoding="utf-8")
        tree = ast.parse(src, filename=fname)
        calls = []
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "dumps"):
                calls.append(node)
        assert calls, fname
        for call in calls:
            kw = {k.arg: k.value for k in call.keywords}
            assert "allow_nan" in kw, f"{fname}:{call.lineno} missing allow_nan=False"
            assert isinstance(kw["allow_nan"], ast.Constant) and kw["allow_nan"].value is False
