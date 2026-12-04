"""A run file this reader does not know is refused with the remedy.

Six readers refuse a shape they do not know.  Each message says what
was expected and what was found, then the same sentence: a newer
version of the reader may read the file.
"""
from pathlib import Path

import pytest

from solps_reader import ft44, ft46, gmtry, nc, plasma, state
from solps_reader.unknown_format import NEWER_READER


def test_an_unknown_fort44_version_names_the_remedy(tmp_path: Path) -> None:
    path = tmp_path / "fort.44"
    path.write_text("90 36 20990101 abcdef\n", encoding="ascii")
    with pytest.raises(ft44.Ft44FormatError) as got:
        ft44.read_ft44(path)
    text = str(got.value)
    assert "unknown fort.44 format version 20990101" in text
    assert "supported:" in text          # what the reader knows stays named
    assert text.endswith(NEWER_READER)


def test_an_unknown_fort46_version_names_the_remedy(tmp_path: Path) -> None:
    path = tmp_path / "fort.46"
    path.write_text("6000 20990101 abcdef\n", encoding="ascii")
    with pytest.raises(ft46.Ft46FormatError) as got:
        ft46.read_ft46(path)
    text = str(got.value)
    assert "unknown fort.46 format version 20990101" in text
    assert text.endswith(NEWER_READER)


def test_a_missing_b2fgmtry_record_names_the_remedy() -> None:
    grid = gmtry.B2fgmtry(version="03.000.010", git_hash=None,
                          nx=2, ny=2, fields={"crx": "x"})
    with pytest.raises(KeyError) as got:
        grid["no_such_record"]
    # a KeyError prints its message inside quotes: read the message itself
    text = got.value.args[0]
    assert "no b2fgmtry record 'no_such_record'" in text
    assert "available:" in text
    assert text.endswith(NEWER_READER)


def test_a_missing_b2fplasma_record_names_the_remedy(tmp_path: Path) -> None:
    # an opened file with no record at all: every access is a miss
    with plasma.B2fplasma(path=tmp_path / "b2fplasma", version="03.000.010",
                          git_hash=None, encoding="ascii", nx=2, ny=2, ns=1,
                          nstra=None, dims_source="the header") as pl:
        with pytest.raises(KeyError) as got:
            pl["te"]
        # a KeyError prints its message inside quotes: read the message itself
        text = got.value.args[0]
        assert "no b2fplasma record 'te'" in text
        assert text.endswith(NEWER_READER)
        with pytest.raises(KeyError) as got_shape:
            pl.shape_of("te")
        assert got_shape.value.args[0].endswith(NEWER_READER)


def test_a_missing_b2fstate_record_names_the_remedy() -> None:
    st = state.B2fstate(header=None, fields={})  # type: ignore[arg-type]
    with pytest.raises(KeyError) as got:
        st["te"]
    # a KeyError prints its message inside quotes: read the message itself
    text = got.value.args[0]
    assert "no b2fstate record 'te'" in text
    assert text.endswith(NEWER_READER)


def test_a_missing_netcdf_variable_names_the_remedy(tmp_path: Path) -> None:
    file = nc.NcFile(path=tmp_path / "b2time.nc", dimensions=[],
                     variables={}, num_records=0, attributes={})
    with pytest.raises(KeyError) as got:
        file.variable("te")
    # a KeyError prints its message inside quotes: read the message itself
    text = got.value.args[0]
    assert "no NetCDF variable 'te'" in text
    assert text.endswith(NEWER_READER)


def test_the_sentence_is_one_and_ascii() -> None:
    assert NEWER_READER.isascii()
    assert NEWER_READER.count(". ") == 1 and NEWER_READER.endswith(".")
    assert "SOLPS-ITER" in NEWER_READER and "solps-reader" in NEWER_READER


def _write_minimal_state(path: Path, *, include_required: bool = True) -> None:
    """Minimal cf-ASCII b2fstate on a 1x1 interior grid (3x3 guard box, 1 species)."""
    lines = [
        "VERSION03.000.010 synth",
        "*cf:    int                3    nx,ny,ns",
        " 1 1 1",
        "*cf:    char               5    label",
        "synth",
    ]
    for name in ("zamin", "zamax", "zn", "am"):
        lines.append(f"*cf:    real               1    {name}")
        lines.append(" 1.0")
    if include_required:
        # 16 required records from na through fch_p (gx=3, gy=3, n2=9, ns=1)
        specs = (
            ("na", 9), ("ne", 9), ("ua", 9), ("uadia", 18),
            ("te", 9), ("ti", 9), ("po", 9), ("fna", 18),
            ("fhe", 18), ("fhi", 18), ("fch", 18), ("fch_32", 18),
            ("fch_52", 18), ("kinrgy", 9), ("time", 1), ("fch_p", 9),
        )
    else:
        specs = (("na", 9),)
    for name, count in specs:
        lines.append(f"*cf:    real    {count:12d}    {name}")
        lines.append(" " + " ".join(["1.0"] * count))
    path.write_text("\n".join(lines) + "\n", encoding="ascii")


def _write_gmtry_without_crx(path: Path) -> None:
    """Valid cf-ASCII b2fgmtry carrying nx,ny only (no crx/cry)."""
    lines = [
        "VERSION03.000.010 synth",
        "*cf:    int                2    nx,ny",
        " 1 1",
    ]
    path.write_text("\n".join(lines) + "\n", encoding="ascii")


def _write_valid_ft44(path: Path) -> None:
    """Valid minimal fort.44 on a 1x1 interior grid with grid field dab2."""
    lines = [
        " 1 1 20160829 synth",
        " 1 0 0",
        "D",
        "*eirene data field dab2 with size 1",
        " 1.0",
    ]
    path.write_text("\n".join(lines) + "\n", encoding="ascii")


def _write_minimal_nc(path: Path) -> None:
    """Valid minimal NetCDF-3 classic file carrying one variable."""
    import numpy as np
    from scipy.io import netcdf_file

    with netcdf_file(str(path), "w") as nf:
        nf.createDimension("time", None)
        v = nf.createVariable("timesa", "d", ("time",))
        v[:] = np.array([0.0, 1.0])


def _run_cli_exit2(argv: list[str], capsys) -> str:
    from solps_reader import cli

    with pytest.raises(SystemExit) as got:
        cli.main(argv)
    assert got.value.code == 2
    err = capsys.readouterr().err
    lines = [ln for ln in err.splitlines() if ln.strip()]
    assert len(lines) == 1, f"expected one clean line, got: {err!r}"
    assert "Traceback" not in err
    return lines[0]


def test_cli_refuses_all_six_readers_with_remedy_sentence(
        checkout_factory, tmp_path: Path, monkeypatch, capsys) -> None:
    """Every one of the six run-file readers exits 2 at the CLI with one
    clean line carrying NEWER_READER (no raw tracebacks, no repr quotes)."""
    import numpy as np
    from solps_reader import cli, floor, mcp
    from test_plasma import _write_binary

    monkeypatch.setenv(floor.REPOS_ENV, str(checkout_factory()))

    # 1. ft44 unknown version
    bad44 = tmp_path / "bad.fort.44"
    bad44.write_text("1 1 20990101 abcdef\n", encoding="ascii")
    line = _run_cli_exit2(["ft44", "summary", str(bad44)], capsys)
    assert NEWER_READER in line

    # 2. ft46 unknown version
    bad46 = tmp_path / "bad.fort.46"
    bad46.write_text("10 20990101 abcdef\n", encoding="ascii")
    line = _run_cli_exit2(["ft46", "summary", str(bad46)], capsys)
    assert NEWER_READER in line

    # 3. nc dump missing variable
    nc_path = tmp_path / "b2time.nc"
    _write_minimal_nc(nc_path)
    line = _run_cli_exit2(
        ["nc", "dump", str(nc_path), "--var", "no_such_var",
         "-o", str(tmp_path / "var.npz")],
        capsys,
    )
    assert "no_such_var" in line
    assert NEWER_READER in line

    # 4. plasma field missing record (CLI and MCP, no repr quotes)
    pl_dir = tmp_path / "plrun"
    pl_dir.mkdir()
    pl_path = pl_dir / "b2fplasma"
    _write_binary(pl_path)
    line = _run_cli_exit2(
        ["plasma", "field", str(pl_path), "no_such_rec", "--dims", "2,3,2"],
        capsys,
    )
    assert "no b2fplasma record 'no_such_rec'" in line
    assert NEWER_READER in line
    assert '": "no b2fplasma' not in line
    assert ": \"no b2fplasma" not in line

    # MCP plasma_field preserves the remedy sentence too (needs sibling b2fstate)
    # Build a 2x3x2 sibling b2fstate for MCP plasma_field
    sib = pl_dir / "b2fstate"
    sib.write_text(
        "VERSION03.000.010 synth\n"
        "*cf:    int                3    nx,ny,ns\n 2 3 2\n"
        "*cf:    char               5    label\nsynth\n"
        "*cf:    real               2    zamin\n 0.0 1.0\n"
        "*cf:    real               2    zamax\n 0.0 1.0\n"
        "*cf:    real               2    zn\n 1.0 1.0\n"
        "*cf:    real               2    am\n 2.0 2.0\n",
        encoding="ascii",
    )
    mcp_ans = mcp.plasma_field(path=str(pl_path), field="no_such_rec")
    assert mcp_ans.startswith("ERROR:")
    assert NEWER_READER in mcp_ans
    assert '"no b2fplasma' not in mcp_ans

    # 5a. state parse-time missing required record
    short_state = tmp_path / "short.b2fstate"
    _write_minimal_state(short_state, include_required=False)
    line = _run_cli_exit2(["state", "summary", str(short_state)], capsys)
    assert "required record" in line
    assert NEWER_READER in line

    # 5b. state diff _catalog_slices KeyError caught cleanly (exit 2, no traceback)
    good_state = tmp_path / "good.b2fstate"
    _write_minimal_state(good_state, include_required=True)
    real_read_state = cli.read_b2fstate

    def _drop_te(p):
        st = real_read_state(p)
        st.fields.pop("te", None)
        return st

    monkeypatch.setattr(cli, "read_b2fstate", _drop_te)
    line = _run_cli_exit2(
        ["state", "diff", str(good_state), str(good_state),
         "-o", str(tmp_path / "diff_no_te")],
        capsys,
    )
    assert "no b2fstate record 'te'" in line
    assert NEWER_READER in line
    assert '"no b2fstate' not in line
    monkeypatch.setattr(cli, "read_b2fstate", real_read_state)

    # 6a. gmtry missing crx in ft44 plot
    good44 = tmp_path / "good.fort.44"
    _write_valid_ft44(good44)
    no_crx = tmp_path / "b2fgmtry"
    _write_gmtry_without_crx(no_crx)
    line = _run_cli_exit2(
        ["ft44", "plot", str(good44), "--field", "dab2",
         "--geometry", str(no_crx), "-o", str(tmp_path / "ft44.png")],
        capsys,
    )
    assert "no b2fgmtry record 'crx'" in line
    assert NEWER_READER in line
    assert '"no b2fgmtry' not in line

    # 6b. gmtry missing crx in state diff
    line = _run_cli_exit2(
        ["state", "diff", str(good_state), str(good_state),
         "--geometry", str(no_crx), "-o", str(tmp_path / "diff_no_crx")],
        capsys,
    )
    assert "no b2fgmtry record 'crx'" in line
    assert NEWER_READER in line
    assert '"no b2fgmtry' not in line

