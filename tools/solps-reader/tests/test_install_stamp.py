"""The install-stamp machinery on the reader side: the catalog build
notifies once per new commit and records in the catalog home;
--version names the recorded commit beside the version number.

The twin module is byte-identical with askthedocs's copy (the gate
below fails the suite on drift); the semantic units (notice-once,
day-one silence, git-less stand-down) are pinned once for the pair
in askthedocs's test file."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from solps_reader import catalog_sources, cli, floor, stamp
from solps_reader import __version__

CATALOG = Path(__file__).resolve().parents[1] / "catalog"
sys.path.insert(0, str(CATALOG))

TWIN = (Path(__file__).resolve().parents[2] / "askthedocs" / "src"
        / "askthedocs" / "stamp.py")
MINE = Path(__file__).resolve().parents[1] / "src" / "solps_reader" / "stamp.py"


def test_the_remedy_names_the_pip_beside_the_interpreter_in_use(
        monkeypatch, tmp_path):
    # an environment with another name than the README's: the command
    # that exists there, by its full path
    elsewhere = tmp_path / "envs" / "ask" / "bin" / "python"
    monkeypatch.setattr(sys, "executable", str(elsewhere))
    assert cli._install_remedy().startswith(
        f"re-run {elsewhere.with_name('pip')} install ")
    # the clone's own environment, the checkout named: the README's
    # spelling (as before)
    checkout = tmp_path / "SOLPS-ITER"
    monkeypatch.setattr(sys, "executable",
                        str(checkout / ".venv" / "bin" / "python"))
    assert cli._install_remedy(checkout).startswith(
        "re-run .venv/bin/pip install ")


def test_the_twin_module_is_byte_identical():
    """Both copies are read from the checkout, never from an installed
    one: an install made before a change to one twin would hide it."""
    import pytest
    if not TWIN.is_file():
        pytest.skip("the sibling package is not beside this one")
    assert MINE.read_bytes() == TWIN.read_bytes(), (
        "the install-stamp twins diverged: change both or neither")


def _git(cwd: Path, *cmd: str) -> None:
    subprocess.run(["git", "-C", str(cwd), *cmd], check=True,
                   capture_output=True)


def _git_init(d: Path) -> None:
    _git(d, "init", "-q")
    _git(d, "config", "user.email", "t@example.invalid")
    _git(d, "config", "user.name", "t")
    _git(d, "add", "-A")
    _git(d, "commit", "-qm", "initial")


def _git_commit(d: Path, name: str) -> None:
    (d / f"note-{name}.txt").write_text(name, encoding="utf-8")
    _git(d, "add", "-A")
    _git(d, "commit", "-qm", name)


def _catalog_copy(tmp: Path) -> Path:
    dst = tmp / "pkg" / "catalog"
    shutil.copytree(
        CATALOG, dst,
        ignore=shutil.ignore_patterns("out", "__pycache__", "*.pyc"))
    return dst


def _write_run(family: Path) -> None:
    import numpy as np
    run = family / "run1"
    run.mkdir(parents=True)
    (run / "fort.44").write_text(
        "2 3 20170328 eirenehash00000000000000000000000000000\n"
        "1 0 0\n"
        "H\n",
        encoding="ascii")
    from scipy.io import netcdf_file as NetCDFFile
    nc = NetCDFFile(str(run / "b2time.nc"), "w")
    nc.createDimension("time", None)
    t = nc.createVariable("timesa", "d", ("time",))
    t[:] = np.linspace(0.0, 1.0, 8)
    m = nc.createVariable("tmne", "d", ("time",))
    m[:] = np.array([1.0] * 7 + [1.001])
    nc.close()
    (run / "b2mn.dat").write_text(
        "*   1.000000E+00  b2xflag\n", encoding="ascii")


def _build(repos: Path, tmp_path: Path, monkeypatch, capfd,
           root: Path, cat: Path):
    monkeypatch.setenv(floor.REPOS_ENV, str(repos))
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "nohome")
    monkeypatch.chdir(tmp_path)
    rc = cli.main(["catalog", "build",
                   "--runs", str(root), "--catalog", str(cat)])
    return rc, capfd.readouterr()


def test_catalog_build_notices_once_per_new_commit(
        checkout_factory, tmp_path: Path, monkeypatch, capfd) -> None:
    # the build act checks the checkout: silent on the first build,
    # one notice line when the checkout moved ahead, quiet on the
    # next build until a genuinely new commit arrives
    repos = checkout_factory()
    _git_init(repos / "SOLPS-ITER")
    root = tmp_path / "myruns"
    _write_run(root)
    cat = _catalog_copy(tmp_path)

    rc, captured = _build(repos, tmp_path, monkeypatch, capfd, root, cat)
    assert rc == 0, captured.err
    assert "notice:" not in captured.out

    _git_commit(repos / "SOLPS-ITER", "second")
    rc, captured = _build(repos, tmp_path, monkeypatch, capfd, root, cat)
    assert rc == 0, captured.err
    assert "notice: the checkout moved from" in captured.out
    assert "since the last build; if you pulled without re-installing" \
        in captured.out
    assert "tools/solps-reader" in captured.out

    rc, captured = _build(repos, tmp_path, monkeypatch, capfd, root, cat)
    assert rc == 0, captured.err
    assert "notice:" not in captured.out


def test_version_line_names_the_recorded_commit(tmp_path):
    try:
        catalog_sources.set_catalog_root(tmp_path)
        plain = cli._version_line()
        assert plain == f"%(prog)s {__version__}"
        assert "checkout" not in plain
        (tmp_path / stamp.STAMP_NAME).write_text(
            "abc1234\n", encoding="utf-8")
        line = cli._version_line()
        assert "last catalog build from checkout abc1234" in line
    finally:
        catalog_sources.set_catalog_root(None)


def test_install_remedy_reflects_mcp_extra(monkeypatch):
    import importlib.util

    monkeypatch.setattr(
        importlib.util, "find_spec",
        lambda name: object() if name == "mcp" else None,
    )
    assert "'tools/solps-reader[mcp]' from" in cli._install_remedy()

    monkeypatch.setattr(importlib.util, "find_spec", lambda name: None)
    got = cli._install_remedy()
    assert "tools/solps-reader from" in got
    assert "[mcp]" not in got

