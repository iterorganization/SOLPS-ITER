"""Fortran float parsing (bare 3-digit exponents, D/d exponents, abutting
numbers) across all six ASCII readers: ft44, ft46, gmtry, state, plasma,
and catalog/f30_mesh."""
from __future__ import annotations

import importlib.util
import io
from pathlib import Path

import numpy as np
import pytest

from solps_reader import ft44, ft46, gmtry, plasma, state

CATALOG = Path(__file__).resolve().parents[1] / "catalog"


def _load_f30_mesh():
    spec = importlib.util.spec_from_file_location(
        "f30_mesh_test_mod", CATALOG / "f30_mesh.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_ft44_reads_bare_exponent_d_exponent_and_abutting_numbers(
        tmp_path: Path) -> None:
    p = tmp_path / "fort.44"
    p.write_text(
        "2 2 20170328 deadbeef\n"
        "1 0 0\n"
        "D\n"
        "*eirene data field dab2 with size      4\n"
        " 1.2345678-105 2.5000000D+02\n"
        " 1.0000000E+00-3.5000000-104\n",
        encoding="utf-8",
    )
    f = ft44.read_ft44(p)
    arr = f["dab2"].ravel(order="F")
    np.testing.assert_allclose(
        arr, [1.2345678e-105, 250.0, 1.0, -3.5e-104], rtol=1e-12)


def test_ft44_raises_with_line_number_on_corrupted_numeric_line(
        tmp_path: Path) -> None:
    p = tmp_path / "fort.44"
    p.write_text(
        "2 2 20170328 deadbeef\n"
        "1 0 0\n"
        "D\n"
        "*eirene data field dab2 with size      4\n"
        " 1.0 2.0 BADTOK\n"
        " 3.0 4.0\n",
        encoding="utf-8",
    )
    with pytest.raises(ft44.Ft44FormatError) as info:
        ft44.read_ft44(p)
    assert "line 5" in str(info.value), str(info.value)


def test_ft46_reads_bare_exponent_d_exponent_and_abutting_numbers(
        tmp_path: Path) -> None:
    p = tmp_path / "fort.46"
    p.write_text(
        "4 20170930 deadbeef\n"
        "1 0 0\n"
        "D\n"
        "*eirene data field pdena with size      4\n"
        " 1.2345678-105-2.5000000d-03 3.0D+01 4.5-102\n",
        encoding="utf-8",
    )
    f = ft46.read_ft46(p)
    arr = f["pdena"].ravel(order="F")
    np.testing.assert_allclose(
        arr, [1.2345678e-105, -2.5e-3, 30.0, 4.5e-102], rtol=1e-12)


def test_ft46_raises_with_line_number_on_corrupted_numeric_line(
        tmp_path: Path) -> None:
    p = tmp_path / "fort.46"
    p.write_text(
        "4 20170930 deadbeef\n"
        "1 0 0\n"
        "D\n"
        "*eirene data field pdena with size      4\n"
        " 1.0 2.0\n"
        " 3.0 OOPS 4.0\n",
        encoding="utf-8",
    )
    with pytest.raises(ft46.Ft46FormatError) as info:
        ft46.read_ft46(p)
    assert "line 6" in str(info.value), str(info.value)


def test_gmtry_state_and_plasma_cf_reader_handles_fortran_floats() -> None:
    # gmtry._read_record is shared by gmtry, state, and ASCII plasma
    hdr = f"{'*cf:':<8}{'real':<8}{4:>12}    testrec\n"
    buf = io.StringIO(
        hdr +
        " 1.2345678-105-2.5000000D+02\n"
        " 3.5d-04 4.0000000+101\n"
    )
    header = buf.readline()
    for err_cls in (gmtry.B2fgmtryFormatError,
                    state.B2fstateFormatError,
                    plasma.B2fplasmaFormatError):
        buf.seek(0)
        header = buf.readline()
        name, rtype, count, vals = gmtry._read_record(buf, header, error=err_cls)
        assert (name, rtype, count) == ("testrec", "real", 4)
        np.testing.assert_allclose(
            vals, [1.2345678e-105, -250.0, 3.5e-4, 4.0e101], rtol=1e-12)


def test_f30_mesh_reads_bare_exponent_d_exponent_and_abutting_numbers(
        tmp_path: Path) -> None:
    f30 = _load_f30_mesh()
    # Minimal 1x1 fort.30 (title line, dimxh=1, dimyh=1, nncut=0, blank line)
    p = tmp_path / "fort.30"
    p.write_text(
        "Geometry from B2\n"
        "1 1 0\n"
        "\n"
        " 1.2345678-105-2.5000000D+00 3.0d+00 4.0-102\n"
        " 5.0D-01-6.0-101 7.0E+00 8.0d+00\n",
        encoding="utf-8",
    )
    xpol, ypol, npoint, dimxh, dimyh = f30.read_fort30(p)
    assert (dimxh, dimyh) == (1, 1)
    assert np.isfinite(xpol).all() and np.isfinite(ypol).all()
    assert np.isclose(xpol[0, 1], 1.2345678e-105, rtol=1e-12)
    assert np.isclose(xpol[1, 1], -2.5, rtol=1e-12)
    assert np.isclose(xpol[1, 0], 3.0, rtol=1e-12)
    assert np.isclose(xpol[0, 0], 4.0e-102, rtol=1e-12)
    assert np.isclose(ypol[0, 1], 0.5, rtol=1e-12)
    assert np.isclose(ypol[1, 1], -6.0e-101, rtol=1e-12)


def test_parse_fortran_floats_handles_abutting_multi_digit_negatives_and_int_exp(
        tmp_path: Path) -> None:
    """Abutting negative numbers with two or more integer digits and
    integer mantissas with exponent letters split to their exact values,
    both directly and through ft44.read_ft44."""
    from solps_reader._fortran_float import parse_fortran_floats

    np.testing.assert_allclose(
        parse_fortran_floats("1.5-12.5"), [1.5, -12.5], rtol=1e-12)
    np.testing.assert_allclose(
        parse_fortran_floats("0.000000-100.25E+00"), [0.0, -100.25], rtol=1e-12)
    np.testing.assert_allclose(
        parse_fortran_floats("2.5-123.45D-02"), [2.5, -1.2345], rtol=1e-12)
    np.testing.assert_allclose(
        parse_fortran_floats("1.5-2e+03"), [1.5, -2000.0], rtol=1e-12)

    p = tmp_path / "fort.44"
    p.write_text(
        "4 2 20170328 deadbeef\n"
        "1 0 0\n"
        "D\n"
        "*eirene data field dab2 with size      8\n"
        " 1.5-12.5 0.000000-100.25E+00\n"
        " 2.5-123.45D-02 1.5-2e+03\n",
        encoding="utf-8",
    )
    f = ft44.read_ft44(p)
    arr = f["dab2"].ravel(order="F")
    np.testing.assert_allclose(
        arr,
        [1.5, -12.5, 0.0, -100.25, 2.5, -1.2345, 1.5, -2000.0],
        rtol=1e-12,
    )


def test_parse_fortran_floats_four_digit_tails_and_guards() -> None:
    """Four-digit abutting integers and two-digit negatives split cleanly,
    while 1-digit end-of-token bare exponents, 3-digit bare exponents,
    D/d exponents, fixed-width positive pairs, and pure labels stay intact."""
    from solps_reader._fortran_float import (
        parse_fortran_floats,
        parse_fortran_floats_or_label,
    )

    # Neighbours: 4-digit tails and 2-digit abutting negative
    np.testing.assert_allclose(
        parse_fortran_floats("1.5-1052"), [1.5, -1052.0], rtol=1e-12)
    np.testing.assert_allclose(
        parse_fortran_floats("0.1234567+1012"), [0.1234567, 1012.0], rtol=1e-12)
    np.testing.assert_allclose(
        parse_fortran_floats("1.5-10.5"), [1.5, -10.5], rtol=1e-12)

    # Guards: 1-digit bare exponent at end of token, 3-digit bare exponent,
    # abutting positive decimals, D/d exponents, and pure label line
    np.testing.assert_allclose(
        parse_fortran_floats("1.2345678-5"), [1.2345678e-5], rtol=1e-12)
    np.testing.assert_allclose(
        parse_fortran_floats("1.0E+00-1.2345678-105"),
        [1.0, -1.2345678e-105],
        rtol=1e-12,
    )
    np.testing.assert_allclose(
        parse_fortran_floats("1.5000002.500000"), [1.5000002, 0.5], rtol=1e-12)
    np.testing.assert_allclose(
        parse_fortran_floats("2.5D+02 3.5d-04"), [250.0, 3.5e-4], rtol=1e-12)
    assert parse_fortran_floats_or_label("*eirene data field dab2") is None
