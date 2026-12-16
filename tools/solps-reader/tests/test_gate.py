"""The floor gate as this package ships it: the twinned module's
checks, wording, verdicts, and the discovery ladder over synthetic
trees; the CLI analysis gate and the MCP startup gate.  The module
is a byte-identical twin of askthedocs's copy: one test compares the
two.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from solps_reader import floor
from solps_reader import mcp as mcp_mod

TWIN = (Path(__file__).resolve().parents[2] / "askthedocs" / "src"
        / "askthedocs" / "floor.py")
MINE = Path(__file__).resolve().parents[1] / "src" / "solps_reader" / "floor.py"


def test_the_twin_module_is_byte_identical():
    """Both copies are read from the checkout, never from an installed
    one: an install made before a change to one twin would hide it."""
    if not TWIN.is_file():
        pytest.skip("the sibling package is not beside this one")
    assert MINE.read_bytes() == TWIN.read_bytes(), (
        "the floor twins diverged: change both or neither")


def test_floor_complete(checkout_factory):
    root = checkout_factory(optional=("SOLPS-GUI",))
    report = floor.check_floor(root / "SOLPS-ITER")
    assert report.ok
    assert "floor: complete" in floor.format_report(report)


def test_missing_submodule_refused_with_remedy(checkout_factory):
    root = checkout_factory(uninitialized={"modules/B2.5"})
    report = floor.check_floor(root / "SOLPS-ITER")
    assert not report.ok
    refusal = floor.format_refusal(report)
    assert "remedy: git submodule update --init modules/B2.5" in refusal
    assert "nothing was built or changed" in refusal


def test_populated_tarball_checkout_accepted_and_empty_still_refused(
        checkout_factory):
    root = checkout_factory(uninitialized={"modules/B2.5"})
    b25 = root / "SOLPS-ITER" / "modules" / "B2.5"
    assert not floor.check_floor(root / "SOLPS-ITER").ok
    (b25 / ".DS_Store").write_text("junk", encoding="utf-8")
    assert not floor.check_floor(root / "SOLPS-ITER").ok
    (b25 / "src").mkdir()
    assert floor.check_floor(root / "SOLPS-ITER").ok


# ------------------------------------------ a folder without a .git
# It counts as populated from a release only when it holds the
# module's own known content; a stray file does not pass.  A folder
# that cannot be read is named so, with the permission as the remedy.

def test_a_stray_file_does_not_pass_an_empty_module(checkout_factory):
    # a note somebody left in the empty module folder is not a release
    root = checkout_factory(uninitialized={"modules/B2.5"})
    (root / "SOLPS-ITER" / "modules" / "B2.5" / "README.txt").write_text(
        "to be initialized\n", encoding="utf-8")
    report = floor.check_floor(root / "SOLPS-ITER")
    assert not report.ok
    assert "remedy: git submodule update --init modules/B2.5" \
        in floor.format_refusal(report)


def test_each_declared_module_is_known_by_its_own_content(checkout_factory):
    modules = {"modules/B2.5", "modules/Carre", "modules/DivGeo",
               "modules/Eirene"}
    root = checkout_factory(uninitialized=modules)
    iter_repo = root / "SOLPS-ITER"
    for path in modules:
        (iter_repo / path / "README.txt").write_text(
            "to be initialized\n", encoding="utf-8")
    assert not floor.check_floor(iter_repo).ok
    for path, witness in floor.TARBALL_CONTENT.items():
        (iter_repo / path / witness).mkdir(parents=True)
    assert floor.check_floor(iter_repo).ok
    assert set(floor.TARBALL_CONTENT) == modules


@pytest.mark.skipif(
    os.name == "nt" or not hasattr(os, "geteuid") or os.geteuid() == 0,
    reason="needs permission bits and a user who is not root")
def test_a_folder_that_cannot_be_read_gets_the_permission_remedy(
        checkout_factory):
    # a module folder of another account, closed to this one: the
    # floor says it cannot be read, never that it is not initialized
    root = checkout_factory()
    b25 = root / "SOLPS-ITER" / "modules" / "B2.5"
    b25.chmod(0o000)
    try:
        report = floor.check_floor(root / "SOLPS-ITER")
    finally:
        b25.chmod(0o700)
    assert not report.ok
    refusal = floor.format_refusal(report)
    assert "modules/B2.5 (present, not readable) at" in refusal
    assert "the right to read it (a permission)" in refusal
    assert "git submodule update --init" not in refusal
    leg = [one for one in report.submodules if one.path == "modules/B2.5"][0]
    assert leg.initialized and not leg.readable


def test_discovery_env_and_ladder_stop(checkout_factory, tmp_path: Path, monkeypatch):
    root = checkout_factory()
    monkeypatch.setenv(floor.REPOS_ENV, str(root))
    assert floor.check_floor().iter_path == root / "SOLPS-ITER"
    # with the variable gone and no checkout anywhere near, the loud
    # stop names every rung and the fix
    monkeypatch.delenv(floor.REPOS_ENV, raising=False)
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(floor.FloorError) as exc:
        floor.discover(cwd=empty, home=tmp_path / "nohome")
    text = str(exc.value)
    assert floor.REPOS_ENV in text and "~/SOLPS-ITER" in text
    assert "git clone --recurse-submodules" in text


def _floorless(monkeypatch, tmp_path: Path) -> None:
    # no env rung, no home clone, and a cwd whose ancestor chain holds
    # no checkout (the synthetic tree nests under tmp_path/repos)
    monkeypatch.delenv(floor.REPOS_ENV, raising=False)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "nohome")
    monkeypatch.chdir(tmp_path)


def test_cli_analysis_gated_without_floor(tmp_path: Path, monkeypatch,
                                          capsys):
    _floorless(monkeypatch, tmp_path)
    with pytest.raises(SystemExit) as exc:
        from solps_reader import cli
        cli.main(["ft44", "summary", str(tmp_path / "no-such-file")])
    assert "no SOLPS-ITER checkout found" in str(exc.value)


def test_cli_analysis_passes_gate_with_floor(checkout_factory,
                                             tmp_path: Path, monkeypatch,
                                             capsys):
    root = checkout_factory()
    monkeypatch.setenv(floor.REPOS_ENV, str(root))
    from solps_reader import cli
    # the gate passes; the command proceeds to its own file error
    with pytest.raises(SystemExit) as exc:
        cli.main(["ft44", "summary", str(tmp_path / "no-such-file")])
    assert exc.value.code == 2
    assert "cannot read" in capsys.readouterr().err


def test_cli_version_and_help_stay_ungated(tmp_path: Path, capsys,
                                           monkeypatch):
    _floorless(monkeypatch, tmp_path)
    from solps_reader import cli
    with pytest.raises(SystemExit) as exc:
        cli.main(["--version"])
    assert exc.value.code == 0
    with pytest.raises(SystemExit) as exc:
        cli.main(["--help"])
    assert exc.value.code == 0


def test_the_help_of_setup_names_every_place_the_ladder_searches(
        tmp_path: Path, capsys, monkeypatch):
    """The one-line help of the ``path`` argument is the only list of
    places many users read: it names each place the gate looks at when
    no path is given, in the order of the common file."""
    _floorless(monkeypatch, tmp_path)
    from solps_reader import cli
    with pytest.raises(SystemExit) as exc:
        cli.main(["setup", "--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    start = out.index("path to the SOLPS-ITER checkout")
    raw = out[start:out.index("options:")]
    # the help is wrapped to the width of the terminal, and a line may
    # end inside a hyphenated word: such a break is no space
    import re
    help_of_path = " ".join(re.sub(r"-\n\s*", "-", raw).split())
    places = ["$SOLPS_REPOS_ROOT", "$SOLPSTOP", "launch directory",
              "an earlier setup recorded", "~/SOLPS-ITER"]
    for place in places:
        assert place in help_of_path, place
    positions = [help_of_path.index(place) for place in places]
    assert positions == sorted(positions)


def test_setup_verb_status_report(checkout_factory, capsys, tmp_path,
                                  monkeypatch):
    # home isolation is LOAD-BEARING: setup records the root into the
    # per-user share, and this test once overwrote the real machine's
    # record with a pytest path (surfaced 2026-11-09)
    root = checkout_factory(optional=("SOLPS-Tutorials",))
    monkeypatch.delenv(floor.REPOS_ENV, raising=False)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "nohome")
    from solps_reader import cli
    code = cli.main(["setup", str(root / "SOLPS-ITER")])
    out = capsys.readouterr().out
    assert code == 0
    assert "SOLPS-ITER checkout:" in out
    assert "initialized" in out and "excepted" in out
    assert "SOLPS-Tutorials" in out
    assert "floor: complete" in out
    assert "run catalog snapshot:" not in out
    assert "next:" in out


def test_setup_verb_refuses_incomplete_floor(checkout_factory, capsys,
                                             tmp_path, monkeypatch):
    root = checkout_factory(uninitialized={"modules/Carre"})
    monkeypatch.delenv(floor.REPOS_ENV, raising=False)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "nohome")
    from solps_reader import cli
    with pytest.raises(SystemExit):
        cli.main(["setup", str(root / "SOLPS-ITER")])


def test_mcp_startup_gate(checkout_factory, tmp_path: Path, monkeypatch):
    root = checkout_factory()
    monkeypatch.setenv(floor.REPOS_ENV, str(root))
    mcp_mod.startup_gate()  # passes with the floor in place
    _floorless(monkeypatch, tmp_path)
    with pytest.raises(SystemExit) as exc:
        mcp_mod.startup_gate()
    assert "no SOLPS-ITER checkout found" in str(exc.value)


def test_discovery_differently_named_checkout_resolves_to_itself(
        checkout_factory, tmp_path: Path):
    """The twinned-module field bug, pinned against THIS copy: a clone
    named anything but SOLPS-ITER resolved to a phantom standard-named
    sibling that does not exist (vacuous floor pass, raw crash deep
    inside).  The checkout resolves to ITSELF, whatever its name."""
    root = checkout_factory(iter_name="SOLPS-ITER_GitHub")
    clone = root / "SOLPS-ITER_GitHub"
    r, i, via = floor.discover(cwd=clone / "modules" / "B2.5")
    assert (r, i) == (root, clone)
    assert via.startswith("the launch directory")
    assert not (root / "SOLPS-ITER").exists()


def test_discovery_solpstop_rung(checkout_factory, tmp_path: Path):
    # the SOLPS-ITER session pointer is a ladder rung in this copy
    # too, below the package variable, above directory-shape guessing
    root = checkout_factory()
    r, i, via = floor.discover(env={"SOLPSTOP": str(root)},
                               cwd=tmp_path / "empty")
    assert (r, i, via) == (root, root / "SOLPS-ITER", "$SOLPSTOP")


def test_floor_refuses_a_phantom_checkout_path(checkout_factory):
    # the vacuous-pass guard: a non-checkout path reports the missing
    # shape instead of reading as zero declared submodules
    root = checkout_factory()
    report = floor.check(root, root / "phantom", "test")
    assert not report.ok
    assert report.missing[0][0] == "SOLPS-ITER checkout"
    assert "point at a checkout" in floor.format_refusal(report)


def test_locked_ancestor_reports_permission_on_recorded_explicit_and_solpstop(
        checkout_factory, tmp_path: Path, monkeypatch, capsys):
    """A mode-000 ancestor on a recorded checkout, explicit setup path, or
    SOLPSTOP prints one clean permission line and exits 2 across Python
    versions, while a locked ladder candidate beside ~/SOLPS-ITER falls
    through to the readable checkout."""
    import os
    if os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0):
        pytest.skip("POSIX non-root permissions required")

    from solps_reader import cli

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.delenv(floor.REPOS_ENV, raising=False)
    monkeypatch.delenv("SOLPSTOP", raising=False)
    empty_cwd = tmp_path / "empty_cwd"
    empty_cwd.mkdir()
    monkeypatch.chdir(empty_cwd)

    locked = tmp_path / "locked_parent"
    repos_locked = checkout_factory(base="locked_parent")
    iter_locked = repos_locked / "SOLPS-ITER"
    floor.record_root(iter_locked)

    locked.chmod(0o000)
    try:
        rc1 = cli.main(["setup"])
        err1 = capsys.readouterr().err
        assert rc1 == 2
        assert str(locked) in err1 and "permission denied" in err1

        rc2 = cli.main(["setup", str(iter_locked)])
        err2 = capsys.readouterr().err
        assert rc2 == 2
        assert str(locked) in err2 and "permission denied" in err2

        monkeypatch.setenv("SOLPSTOP", str(iter_locked))
        rc3 = cli.main(["setup"])
        err3 = capsys.readouterr().err
        assert rc3 == 2
        assert str(locked) in err3 and "permission denied" in err3
        monkeypatch.delenv("SOLPSTOP", raising=False)

        # Locked recorded checkout or $SOLPSTOP beside a good ~/SOLPS-ITER -> good one wins.
        good_root = checkout_factory(base="home")
        _, found_iter, via = floor.discover(cwd=empty_cwd, home=home)
        assert found_iter == good_root / "SOLPS-ITER"
        assert via == "~/SOLPS-ITER"

        monkeypatch.setenv("SOLPSTOP", str(iter_locked))
        _, found_iter2, via2 = floor.discover(cwd=empty_cwd, home=home)
        assert found_iter2 == good_root / "SOLPS-ITER"
        assert via2 == "~/SOLPS-ITER"
        monkeypatch.delenv("SOLPSTOP", raising=False)
    finally:
        locked.chmod(0o755)
