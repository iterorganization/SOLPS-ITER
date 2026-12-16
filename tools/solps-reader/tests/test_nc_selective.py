"""Selective NetCDF loading and streaming summary tests."""
from __future__ import annotations

import warnings
from pathlib import Path

import numpy as np
import pytest
from scipy.io import netcdf_file as NetCDFFile

from solps_reader import cli, nc


def _make_sample_nc(path: Path, nrecs: int = 12) -> Path:
    with NetCDFFile(str(path), "w") as f:
        f.title = "synthetic"
        f.createDimension("time", None)
        f.createDimension("nx", 4)
        f.createDimension("ny", 3)
        f.createDimension("slen", 5)

        sc = f.createVariable("ntstep", "d", ())
        sc[()] = float(nrecs)

        coord = f.createVariable("dsi", "d", ("nx",))
        coord[:] = np.arange(4, dtype=float) + 0.5

        lbl = f.createVariable("label", "c", ("slen",))
        lbl[:] = list("hello")

        t = f.createVariable("timesa", "d", ("time",))
        t.units = "s "
        tr = f.createVariable("tmne", "d", ("time",))
        tr.units = "m^-3 "
        all_nan = f.createVariable("badtrace", "d", ("time",))
        movie = f.createVariable("ne3da", "d", ("time", "nx", "ny"))

        if nrecs > 0:
            t[:] = np.linspace(0.0, 1.0, nrecs)
            vals = np.linspace(1.0, 2.0, nrecs)
            if nrecs > 2:
                vals[1] = float("nan")
            tr[:] = vals
            all_nan[:] = np.full(nrecs, float("nan"))
            movie[:] = np.arange(nrecs * 12, dtype=float).reshape(nrecs, 4, 3)
    return path


def test_load_nc_selective_variables_and_max_ndim(tmp_path: Path) -> None:
    p = _make_sample_nc(tmp_path / "b2time.nc", nrecs=10)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        full = nc.load_nc(p)
        one = nc.load_nc(p, variables=["tmne"])
        low_d = nc.load_nc(p, max_ndim=1)

    assert set(full.keys()) == {"ntstep", "dsi", "label", "timesa", "tmne", "badtrace", "ne3da"}
    assert one.keys() == ["tmne"]
    assert np.array_equal(one["tmne"], full["tmne"], equal_nan=True)
    assert one["tmne"].dtype == full["tmne"].dtype
    assert one["tmne"].flags.writeable

    assert "ne3da" not in low_d.variables
    assert set(low_d.keys()) == {"ntstep", "dsi", "label", "timesa", "tmne", "badtrace"}
    for name in low_d.keys():
        eq_nan = low_d[name].dtype.kind in "fc"
        assert np.array_equal(low_d[name], full[name], equal_nan=eq_nan)


@pytest.mark.parametrize("nrecs", [0, 1, 15])
def test_load_nc_chunked_path_matches_full_load(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, nrecs: int
) -> None:
    p = _make_sample_nc(tmp_path / f"b2time_{nrecs}.nc", nrecs=nrecs)
    full = nc.load_nc(p)

    monkeypatch.setattr(nc, "_MMAP_DIRECT_BYTES", 0)
    monkeypatch.setattr(nc, "_STREAM_CHUNK_BYTES", 256)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        chunked_all = nc.load_nc(p)
        chunked_1d = nc.load_nc(p, max_ndim=1)
        chunked_one = nc.load_nc(p, variables=["ne3da"])

    assert chunked_all.keys() == full.keys()
    for name in full.keys():
        eq_nan = chunked_all[name].dtype.kind in "fc"
        assert np.array_equal(chunked_all[name], full[name], equal_nan=eq_nan)
        assert chunked_all[name].dtype == full[name].dtype
        assert chunked_all[name].shape == full[name].shape
        assert chunked_all[name].flags.writeable

    assert "ne3da" not in chunked_1d.variables
    assert chunked_one.keys() == ["ne3da"]
    assert np.array_equal(chunked_one["ne3da"], full["ne3da"], equal_nan=True)


@pytest.mark.parametrize("nrecs", [0, 1, 15])
def test_summarize_nc_matches_format_nc_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, nrecs: int
) -> None:
    p = _make_sample_nc(tmp_path / f"sum_{nrecs}.nc", nrecs=nrecs)
    monkeypatch.setattr(nc, "_STREAM_CHUNK_BYTES", 256)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        expected = cli.format_nc_summary(nc.load_nc(p), path=str(p))
        streamed = cli.format_nc_summary(nc.summarize_nc(p), path=str(p))
    assert streamed == expected


def test_nc_cli_dump_missing_var_lists_all_names(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    p = _make_sample_nc(tmp_path / "b2time.nc", nrecs=8)
    out_npz = tmp_path / "out.npz"
    parser = cli.build_parser()
    args = parser.parse_args(["nc", "dump", str(p), "--var", "tm", "-o", str(out_npz)])
    ncf = nc.load_nc(p, variables=[args.var])
    all_names = nc.nc_variable_names(p)
    with pytest.raises(SystemExit) as exc:
        cli._run_nc_dump(parser, ncf, args, all_names=all_names)
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert "did you mean: tmne" in err

    args_miss = parser.parse_args(["nc", "dump", str(p), "--var", "zzz", "-o", str(out_npz)])
    with pytest.raises(SystemExit) as exc2:
        cli._run_nc_dump(parser, ncf, args_miss, all_names=all_names)
    assert exc2.value.code == 2
    err2 = capsys.readouterr().err
    assert "lists all 7 names" in err2
