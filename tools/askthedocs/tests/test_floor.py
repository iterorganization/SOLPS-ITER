"""The floor gate: checks, wording, verdicts, and the discovery
ladder, all over synthetic trees.

The floor module is twinned byte-identical with solps-reader's; these
tests pin THIS copy's behavior, and one test compares the two copies
byte for byte.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from askthedocs import floor

TWIN = (Path(__file__).resolve().parents[2] / "solps-reader" / "src"
        / "solps_reader" / "floor.py")
MINE = Path(__file__).resolve().parents[1] / "src" / "askthedocs" / "floor.py"


def test_the_twin_module_is_byte_identical():
    """Both copies are read from the checkout, never from an installed
    one: an install made before a change to one twin would hide it."""
    if not TWIN.is_file():
        pytest.skip("the sibling package is not beside this one")
    assert MINE.read_bytes() == TWIN.read_bytes(), (
        "the floor twins diverged: change both or neither")


def test_floor_complete(checkout: Path):
    report = floor.check_floor(checkout / "SOLPS-ITER")
    assert report.ok
    assert not report.missing
    assert report.repos == {
        "SOLPS-ITER": checkout / "SOLPS-ITER",
        "SOLPS-GUI": checkout / "SOLPS-GUI",
        "SOLPS-Tutorials": checkout / "SOLPS-Tutorials",
    }
    text = floor.format_report(report)
    assert "floor: complete" in text
    assert "modules/B2.5" in text and "initialized" in text
    assert "excepted" in text  # adas


def test_missing_submodule_refused_with_remedy(checkout_factory):
    root = checkout_factory(uninitialized={"modules/Eirene"})
    report = floor.check_floor(root / "SOLPS-ITER")
    assert not report.ok
    refusal = floor.format_refusal(report)
    assert "modules/Eirene" in refusal
    assert "remedy: git submodule update --init modules/Eirene" in refusal
    assert "nothing was built or changed" in refusal


def test_populated_tarball_checkout_accepted_and_empty_still_refused(
        checkout_factory):
    root = checkout_factory(uninitialized={"modules/B2.5"})
    b25 = root / "SOLPS-ITER" / "modules" / "B2.5"
    # Empty directory is still refused
    assert not floor.check_floor(root / "SOLPS-ITER").ok
    # Hidden file alone is still refused
    (b25 / ".DS_Store").write_text("junk", encoding="utf-8")
    assert not floor.check_floor(root / "SOLPS-ITER").ok
    # Non-hidden content (release tarball without .git) is accepted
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


def test_excepted_submodule_never_required(checkout_factory):
    # adas carries no .git in every synthetic checkout; the floor
    # still passes
    root = checkout_factory()
    assert floor.check_floor(root / "SOLPS-ITER").ok


def test_optional_legs_reported_not_refused(checkout_factory):
    root = checkout_factory()  # neither optional leg exists
    report = floor.check_floor(root / "SOLPS-ITER")
    assert report.ok
    assert report.optional == [("SOLPS-GUI", False),
                               ("SOLPS-Tutorials", False)]
    assert set(report.repos) == {"SOLPS-ITER"}


def test_discovery_explicit_wins(checkout_factory, tmp_path: Path,
                                 monkeypatch):
    first = checkout_factory(optional=("SOLPS-GUI",))
    second = checkout_factory(base="repos2")
    monkeypatch.setenv(floor.REPOS_ENV, str(second))
    root, iter_path, via = floor.discover(first / "SOLPS-ITER",
                                          cwd=tmp_path / "unrelated")
    assert root == first
    assert via == "the path given to setup"


def test_discovery_env_as_root_and_as_checkout(checkout_factory,
                                               tmp_path: Path,
                                               monkeypatch):
    root = checkout_factory(optional=("SOLPS-Tutorials",))
    monkeypatch.setenv(floor.REPOS_ENV, str(root))
    r, i, via = floor.discover(cwd=tmp_path / "elsewhere")
    assert (r, via) == (root, f"${floor.REPOS_ENV}")
    # the same variable pointing directly at the checkout also answers
    monkeypatch.setenv(floor.REPOS_ENV, str(root / "SOLPS-ITER"))
    r2, i2, _ = floor.discover(cwd=tmp_path / "elsewhere")
    assert r2 == root and i2 == root / "SOLPS-ITER"


def test_discovery_launch_directory_ancestors(checkout_factory,
                                              monkeypatch):
    monkeypatch.delenv(floor.REPOS_ENV, raising=False)
    root = checkout_factory()
    deep = root / "SOLPS-ITER" / "modules" / "B2.5" / "src"
    deep.mkdir(parents=True, exist_ok=True)
    r, i, via = floor.discover(cwd=deep)
    assert r == root and i == root / "SOLPS-ITER"
    assert via.startswith("the launch directory")


def test_discovery_home_clone(checkout_factory, tmp_path: Path,
                              monkeypatch):
    monkeypatch.delenv(floor.REPOS_ENV, raising=False)
    root = checkout_factory()
    # the home rung answers when the clone sits directly under the
    # (fake) home directory
    r, i, via = floor.discover(home=root, cwd=tmp_path / "empty")
    assert (r, via) == (root, "~/SOLPS-ITER")
    assert i == root / "SOLPS-ITER"


def test_discovery_loud_stop_lists_the_ladder(checkout_factory,
                                              tmp_path: Path,
                                              monkeypatch):
    checkout_factory()  # exists under tmp_path/repos, never on the cwd chain
    empty_home = tmp_path / "home"
    empty_home.mkdir()
    monkeypatch.delenv(floor.REPOS_ENV, raising=False)
    with pytest.raises(floor.FloorError) as exc:
        floor.discover(cwd=tmp_path / "empty", home=empty_home)
    text = str(exc.value)
    assert str(floor.REPOS_ENV) in text
    assert "~/SOLPS-ITER" in text
    assert "git clone --recurse-submodules" in text


def test_discovery_recorded_root_answers_from_any_directory(
        checkout_factory, tmp_path: Path, monkeypatch):
    # the install-time fact: setup wrote the root beside the index;
    # a service or CLI started anywhere resolves the corpus through it
    root = checkout_factory(optional=("SOLPS-GUI",))
    home = tmp_path / "home"
    floor.record_root(root, share=home / ".local" / "share" / "askthedocs")
    monkeypatch.delenv(floor.REPOS_ENV, raising=False)
    r, i, via = floor.discover(cwd=tmp_path / "unrelated", home=home)
    assert (r, i) == (root, root / "SOLPS-ITER")
    assert via.startswith("the recorded root")


def test_discovery_recorded_root_outranks_home_clone(
        checkout_factory, tmp_path: Path, monkeypatch):
    # the record is the newer install-time fact than ~/SOLPS-ITER
    root = checkout_factory(base="repos")
    home = tmp_path / "home"
    home.mkdir()
    # a DIFFERENT checkout sits directly under the fake home
    home_clone = home / "SOLPS-ITER"
    home_clone.mkdir(parents=True)
    (home_clone / ".gitmodules").write_text("[submodule \"Eirene\"]\n"
                                            "\tpath = modules/Eirene\n",
                                            encoding="utf-8")
    (home_clone / "modules").mkdir()
    floor.record_root(root, share=home / ".local" / "share" / "askthedocs")
    monkeypatch.delenv(floor.REPOS_ENV, raising=False)
    r, _i, via = floor.discover(cwd=tmp_path / "unrelated", home=home)
    assert r == root
    assert via.startswith("the recorded root")


def test_discovery_launch_directory_outranks_the_record(
        checkout_factory, tmp_path: Path, monkeypatch):
    # standing inside a checkout beats the record (dev-world freshness)
    recorded_root = checkout_factory(base="repos-recorded")
    live_root = checkout_factory(base="repos-live")
    home = tmp_path / "home"
    floor.record_root(recorded_root,
                      share=home / ".local" / "share" / "askthedocs")
    monkeypatch.delenv(floor.REPOS_ENV, raising=False)
    r, _i, via = floor.discover(cwd=live_root / "SOLPS-ITER", home=home)
    assert r == live_root
    assert via.startswith("the launch directory")


def test_discovery_stale_record_falls_through(checkout_factory,
                                              tmp_path: Path,
                                              monkeypatch):
    # a record pointing at a moved/deleted corpus is never trusted
    home = tmp_path / "home"
    share = home / ".local" / "share" / "askthedocs"
    share.mkdir(parents=True)
    (share / floor.RECORD_NAME).write_text(
        str(tmp_path / "gone" / "long" / "ago") + "\n", encoding="utf-8")
    monkeypatch.delenv(floor.REPOS_ENV, raising=False)
    with pytest.raises(floor.FloorError) as exc:
        floor.discover(cwd=tmp_path / "empty", home=home)
    assert "the recorded root" in str(exc.value)  # named in the tried list


def test_discovery_recorded_root_reads_an_explicit_share(
        checkout_factory, tmp_path: Path, monkeypatch):
    # the index-home redirect: the record is read from the directory
    # handed in, not the per-user package share; callers that pass no
    # share keep the package-share path exactly
    root = checkout_factory(optional=("SOLPS-GUI",))
    home = tmp_path / "home"
    index_home = tmp_path / "scratch" / "atd"
    floor.record_root(root, share=index_home)
    monkeypatch.delenv(floor.REPOS_ENV, raising=False)
    with pytest.raises(floor.FloorError):
        floor.discover(cwd=tmp_path / "unrelated", home=home)
    r, i, via = floor.discover(cwd=tmp_path / "unrelated", home=home,
                               share=index_home)
    assert (r, i) == (root, root / "SOLPS-ITER")
    assert via.startswith("the recorded root")


def test_setup_records_the_repos_root(indexable_checkout, tmp_path: Path,
                                       capsys):
    # the e2e: run_setup writes the install-time fact beside the
    # index it builds (freshness runs refresh it too)
    from askthedocs import setup as setup_mod
    share = tmp_path / "share"
    setup_mod.run_setup(indexable_checkout / "SOLPS-ITER", share=share)
    record = share / floor.RECORD_NAME
    assert record.is_file()
    assert record.read_text(encoding="utf-8").strip() == \
        str((indexable_checkout / "SOLPS-ITER").resolve())


def test_explicit_path_that_is_not_a_checkout(tmp_path: Path):
    bare = tmp_path / "bare"
    bare.mkdir()
    with pytest.raises(floor.FloorError) as exc:
        floor.discover(bare)
    assert ".gitmodules" in str(exc.value)


def test_check_floor_one_call(checkout_factory):
    root = checkout_factory(optional=("SOLPS-GUI",))
    report = floor.check_floor(root / "SOLPS-ITER")
    assert report.ok
    assert report.via == "the path given to setup"


def test_discovery_differently_named_checkout_resolves_to_itself(
        checkout_factory, monkeypatch):
    """The field bug: a clone named anything but SOLPS-ITER, found by
    the launch-directory walk, resolved to a phantom standard-named
    sibling that does not exist; the floor then passed vacuously and
    the build crashed deep inside on a raw missing-file error.  The
    checkout resolves to ITSELF, whatever its folder is named."""
    root = checkout_factory(iter_name="SOLPS-ITER_GitHub")
    clone = root / "SOLPS-ITER_GitHub"
    deep = clone / "modules" / "B2.5"
    deep.mkdir(parents=True, exist_ok=True)
    r, i, via = floor.discover(cwd=deep)
    assert (r, i) == (root, clone)
    assert via.startswith("the launch directory")
    # no phantom sibling beside it
    assert not (root / "SOLPS-ITER").exists()


def test_discovery_solpstop_rung(checkout_factory, tmp_path: Path):
    # the SOLPS-ITER session pointer resolves like the package
    # variable: as the repos root or as the checkout itself
    root = checkout_factory()
    r, i, via = floor.discover(env={"SOLPSTOP": str(root)},
                               cwd=tmp_path / "empty")
    assert (r, i, via) == (root, root / "SOLPS-ITER", "$SOLPSTOP")
    r2, i2, _ = floor.discover(env={"SOLPSTOP": str(root / "SOLPS-ITER")},
                               cwd=tmp_path / "empty")
    assert (r2, i2) == (root, root / "SOLPS-ITER")


def test_discovery_solpstop_below_repos_env(checkout_factory,
                                            tmp_path: Path):
    # an explicit package variable outranks the session pointer
    from_env = checkout_factory(base="from-env")
    from_solpstop = checkout_factory(base="from-solpstop")
    r, i, via = floor.discover(
        env={floor.REPOS_ENV: str(from_env),
             "SOLPSTOP": str(from_solpstop)},
        cwd=tmp_path / "empty")
    assert via == f"${floor.REPOS_ENV}"
    assert r == from_env


def test_discovery_solpstop_above_launch_directory(checkout_factory):
    # the session pointer is an explicit declaration: it outranks
    # directory-shape guessing from the launch directory
    from_solpstop = checkout_factory(base="from-solpstop")
    from_launch = checkout_factory(base="from-launch")
    r, i, via = floor.discover(
        env={"SOLPSTOP": str(from_solpstop)},
        cwd=from_launch / "SOLPS-ITER")
    assert via == "$SOLPSTOP"
    assert r == from_solpstop


def test_discovery_stale_solpstop_named_in_the_trail(
        checkout_factory, tmp_path: Path):
    # a session pointer that resolves to nothing falls through to the
    # lower rungs, and the loud stop names it like every stale rung
    from_launch = checkout_factory()
    r, i, via = floor.discover(env={"SOLPSTOP": "/definitely/not/a/checkout"},
                               cwd=from_launch / "SOLPS-ITER")
    assert via.startswith("the launch directory")
    empty_home = tmp_path / "home"
    empty_home.mkdir()
    with pytest.raises(floor.FloorError) as exc:
        floor.discover(env={"SOLPSTOP": "/definitely/not/a/checkout"},
                       cwd=tmp_path / "empty", home=empty_home)
    assert "$SOLPSTOP" in str(exc.value)


def test_floor_refuses_a_phantom_checkout_path(checkout_factory):
    """The vacuous-pass guard: a resolved path that is not a checkout
    reports the missing shape, so it can never read as zero declared
    submodules and pass."""
    root = checkout_factory()
    phantom = root / "SOLPS-ITER_GitHub"   # does not exist
    report = floor.check(root, phantom, "test")
    assert not report.ok
    assert report.missing[0][0] == "SOLPS-ITER checkout"
    refusal = floor.format_refusal(report)
    assert "point at a checkout" in refusal
    assert "nothing was built or changed" in refusal


def test_the_help_of_setup_names_every_place_the_ladder_searches(capsys):
    """The one-line help of the ``path`` argument is the only list of
    places many users read: it names each place the gate looks at when
    no path is given, in the order of the common file."""
    from askthedocs import cli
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


def test_corpus_submodule_state_accepts_tarball_populated_submodule(
        tmp_path: Path, monkeypatch):
    """A submodule unpacked from a release tarball (holds the module's
    known content folder, no .git) reads as initialized in corpus.py,
    matching floor._submodule_state."""
    from askthedocs import corpus
    iter_dir = tmp_path / "SOLPS-ITER"
    b25 = iter_dir / "modules" / "B2.5"
    (b25 / "src").mkdir(parents=True)
    empty_eirene = iter_dir / "modules" / "Eirene"
    empty_eirene.mkdir(parents=True)
    (empty_eirene / "stray.txt").write_text("not a release", encoding="utf-8")

    ls_tree = (
        "160000 commit 1111111111111111111111111111111111111111\tmodules/B2.5\n"
        "160000 commit 2222222222222222222222222222222222222222\tmodules/Eirene\n"
    )
    monkeypatch.setattr(corpus, "_git", lambda repo, *a: ls_tree)
    state = corpus.submodule_state({"SOLPS-ITER": iter_dir})
    assert state["SOLPS-ITER"]["modules/B2.5"] is True
    assert state["SOLPS-ITER"]["modules/Eirene"] is False


def test_corpus_submodule_state_falls_back_to_gitmodules_without_git(
        tmp_path: Path):
    """Without .git (tarball checkout) or without git, submodule_state
    reads .gitmodules and applies the floor's presence rule, returning
    {} without raising on absent, unreadable, or malformed .gitmodules."""
    import os
    from askthedocs import corpus
    gm_text = (
        '[submodule "modules/B2.5"]\n\tpath = modules/B2.5\n'
        '[submodule "modules/Carre"]\n\tpath = modules/Carre\n'
        '[submodule "modules/DivGeo"]\n\tpath = modules/DivGeo\n'
        '[submodule "modules/Eirene"]\n\tpath = modules/Eirene\n'
    )

    # 1. Four empty module folders, no .git: all four False.
    empty_tb = tmp_path / "empty_tb"
    empty_tb.mkdir()
    (empty_tb / ".gitmodules").write_text(gm_text, encoding="utf-8")
    for sub in ("modules/B2.5", "modules/Carre", "modules/DivGeo", "modules/Eirene"):
        (empty_tb / sub).mkdir(parents=True)
    assert corpus.submodule_state({"SOLPS-ITER": empty_tb}) == {
        "SOLPS-ITER": {
            "modules/B2.5": False, "modules/Carre": False,
            "modules/DivGeo": False, "modules/Eirene": False,
        }
    }

    # 2. Populated tarball module (B2.5/src) reads True, others False.
    (empty_tb / "modules" / "B2.5" / "src").mkdir()
    assert corpus.submodule_state({"SOLPS-ITER": empty_tb}) == {
        "SOLPS-ITER": {
            "modules/B2.5": True, "modules/Carre": False,
            "modules/DivGeo": False, "modules/Eirene": False,
        }
    }

    # 3. Neither .git nor .gitmodules: honest {}.
    bare = tmp_path / "bare"
    bare.mkdir()
    assert corpus.submodule_state({"SOLPS-ITER": bare}) == {}

    # 4. Malformed .gitmodules without git: honest {}, no traceback.
    mal = tmp_path / "malformed"
    mal.mkdir()
    (mal / ".gitmodules").write_text('[submodule "broken\n\tpath = x\n',
                                     encoding="utf-8")
    assert corpus.submodule_state({"SOLPS-ITER": mal}) == {}

    # 5. Unreadable .gitmodules (000) without git: honest {}, no traceback.
    if os.name != "nt" and not (hasattr(os, "geteuid") and os.geteuid() == 0):
        unr = tmp_path / "unreadable"
        unr.mkdir()
        gm = unr / ".gitmodules"
        gm.write_text(gm_text, encoding="utf-8")
        gm.chmod(0o000)
        try:
            assert corpus.submodule_state({"SOLPS-ITER": unr}) == {}
        finally:
            gm.chmod(0o644)


def test_corpus_submodule_state_ignores_stale_gitmodules_in_healthy_git_repo(
        tmp_path: Path, monkeypatch):
    """When git answers authoritatively for a repository with zero gitlinks
    at HEAD, a stale .gitmodules section must not trigger the tarball
    fallback or falsely report an uninitialized submodule."""
    from askthedocs import corpus

    repo = tmp_path / "SOLPS-Tutorials"
    repo.mkdir()
    (repo / ".gitmodules").write_text(
        '[submodule "old-thing"]\n\tpath = old-thing\n', encoding="utf-8")

    # Case 1: git ls-tree succeeded with non-gitlink files (no 160000 entries)
    monkeypatch.setattr(
        corpus, "_git",
        lambda base, *args: "100644 blob " + "a" * 40 + "\tREADME.md")
    assert corpus.submodule_state({"SOLPS-Tutorials": repo}) == {}

    # Case 2: git ls-tree succeeded on an empty tree (empty stdout, not None)
    monkeypatch.setattr(corpus, "_git", lambda base, *args: "")
    assert corpus.submodule_state({"SOLPS-Tutorials": repo}) == {}

    # Case 3: git could not answer (None) -> tarball fallback still runs
    monkeypatch.setattr(corpus, "_git", lambda base, *args: None)
    assert corpus.submodule_state({"SOLPS-Tutorials": repo}) == {
        "SOLPS-Tutorials": {"old-thing": False}
    }


def test_run_index_build_turns_carry_error_into_one_line_runtime_error(
        tmp_path: Path, monkeypatch):
    """CarryError inside run_index_build becomes a one-line RuntimeError
    (which setup turns into a clean SystemExit, exit 1) rather than an
    uncaught traceback."""
    from askthedocs import build as build_mod
    from askthedocs import setup
    from askthedocs.progress import Progress

    def boom(*_a, **_k):
        raise build_mod.CarryError("SOLPS-ITER/modules/B2.5 is absent")

    monkeypatch.setattr(setup, "_index_build", boom)
    with pytest.raises(RuntimeError) as info:
        setup.run_index_build(
            {"SOLPS-ITER": tmp_path}, bar=Progress(capture=True),
            final_dir=tmp_path / "share")
    assert str(info.value) == "error: SOLPS-ITER/modules/B2.5 is absent"


def test_setup_records_custom_named_checkout_and_resolves_relative_home(
        checkout_factory, tmp_path: Path, monkeypatch):
    """Setup records report.iter_path (not its parent) so a clone not
    named SOLPS-ITER is rediscovered from any directory; record_home
    always stores an absolute resolved path."""
    from askthedocs import locate, setup
    root = checkout_factory()
    custom_iter = root / "checkout-ro"
    (root / "SOLPS-ITER").rename(custom_iter)
    home = tmp_path / "home"
    share = home / ".local" / "share" / "askthedocs"
    share.mkdir(parents=True)
    # pre-place a dummy db so run_setup returns after recording repos-root
    (share / locate.DB_NAME).write_bytes(b"")
    monkeypatch.setattr(setup, "_freshness_block", lambda *_a, **_k: 0)
    monkeypatch.setattr(Path, "home", lambda: home)
    assert setup.run_setup(str(custom_iter), force=False, share=share) == 0

    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    r, i, _via = floor.discover(env={}, cwd=elsewhere, home=home, share=share)
    assert i == custom_iter.resolve()
    assert r == root.resolve()

    # relative home passed to record_home resolves to absolute
    start = tmp_path / "start"
    rel_idx = start / "my-rel-index"
    rel_idx.mkdir(parents=True)
    monkeypatch.chdir(start)
    locate.record_home(Path("my-rel-index"))
    stored = (share / locate.HOME_POINTER_NAME).read_text(encoding="utf-8").strip()
    assert Path(stored).is_absolute(), stored
    assert Path(stored) == rel_idx.resolve()
    monkeypatch.chdir(elsewhere)
    assert locate.index_home() == rel_idx.resolve()


@pytest.mark.skipif(
    os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
    reason="POSIX non-root permissions required",
)
def test_unreadable_gitmodules_and_unreadable_submodule_report(
        checkout_factory):
    """An unreadable .gitmodules is refused with a permission remedy,
    and format_report prints NOT READABLE for an unreadable submodule."""
    root = checkout_factory(uninitialized={"modules/B2.5"})
    iter_path = root / "SOLPS-ITER"
    gm = iter_path / ".gitmodules"
    gm.chmod(0o000)
    try:
        rep = floor.check(root, iter_path, "test")
        assert not rep.ok
        refusal = floor.format_refusal(rep)
        assert ".gitmodules" in refusal
        assert "permission" in refusal
    finally:
        gm.chmod(0o644)

    b25 = iter_path / "modules" / "B2.5"
    b25.chmod(0o000)
    try:
        rep2 = floor.check(root, iter_path, "test")
        assert not rep2.ok
        report_text = floor.format_report(rep2)
        assert "modules/B2.5       NOT READABLE" in report_text
        assert "modules/B2.5       initialized" not in report_text
        assert "floor: INCOMPLETE" in report_text
    finally:
        b25.chmod(0o755)


@pytest.mark.skipif(
    os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
    reason="POSIX non-root permissions required",
)
def test_locked_ancestor_reports_permission_across_cli_ladder_and_service(
        checkout_factory, tmp_path: Path, monkeypatch, capsys):
    """A mode-000 ancestor on a recorded or explicit index home or checkout
    produces one clean permission line (exit 2 on CLI, named 503 on service)
    rather than a PermissionError traceback (3.10-3.13) or false missing
    refusal (3.14); locked ladder candidates beside a good one are skipped."""
    from fastapi.testclient import TestClient
    from askthedocs import cli, locate, service
    from tests.conftest import make_store

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.delenv(floor.REPOS_ENV, raising=False)
    monkeypatch.delenv("SOLPSTOP", raising=False)
    monkeypatch.delenv(locate.HOME_ENV, raising=False)
    monkeypatch.delenv(locate.DB_ENV, raising=False)
    locate.set_index_home(None)

    empty_cwd = tmp_path / "empty_cwd"
    empty_cwd.mkdir()
    monkeypatch.chdir(empty_cwd)

    locked = tmp_path / "locked_parent"
    locked.mkdir()
    idx_dir = locked / "idx"
    make_store(idx_dir)
    (idx_dir / locate.SUMMARY_NAME).write_text(
        f'{{"schema": "{locate.BUILD_SCHEMA}"}}\n', encoding="utf-8")

    repos_locked = checkout_factory(base="locked_parent")
    iter_locked = repos_locked / "SOLPS-ITER"

    locate.record_home(idx_dir)
    floor.record_root(iter_locked)

    locked.chmod(0o000)
    try:
        # 1. Recorded index home under 000 parent -> CLI exits 2 with permission line
        rc_search = cli.main(["search", "drifts"])
        err_search = capsys.readouterr().err
        assert rc_search == 2
        assert str(locked) in err_search and "permission denied" in err_search
        assert "no askthedocs index" not in err_search

        # 2. Explicit --home under 000 parent -> CLI exits 2 with permission line
        rc_home = cli.main(["search", "--home", str(idx_dir), "drifts"])
        err_home = capsys.readouterr().err
        assert rc_home == 2
        assert str(locked) in err_home and "permission denied" in err_home

        # 3. Recorded checkout and explicit --iter under 000 parent -> exit 2
        rc_setup = cli.main(["setup", str(iter_locked)])
        err_setup = capsys.readouterr().err
        assert rc_setup == 2
        assert str(locked) in err_setup and "permission denied" in err_setup

        monkeypatch.setenv("SOLPSTOP", str(iter_locked))
        with pytest.raises(floor.UnreadablePathError, match="permission denied"):
            floor.discover(cwd=empty_cwd, home=home)
        monkeypatch.delenv("SOLPSTOP", raising=False)

        # 4. Service face with recorded index under 000 parent -> 503 with reason, alive
        ign = b"\x01" * 32
        app = service.create_app(ign=ign, idle_timeout=0)
        client = TestClient(app)
        resp = client.get("/search", params={"q": "drifts"},
                          headers={"X-Askthedocs-Ign": ign.hex()})
        assert resp.status_code == 503
        detail = resp.json()["detail"]
        assert str(locked) in detail and "permission denied" in detail
        assert client.get("/openapi.json").status_code == 200

        # 5. Locked ladder candidate beside a good one -> good one wins
        good_root = checkout_factory(base="home")
        _, found_iter, via = floor.discover(cwd=empty_cwd, home=home)
        assert found_iter == good_root / "SOLPS-ITER"
        assert via == "~/SOLPS-ITER"

        monkeypatch.setenv("SOLPSTOP", str(iter_locked))
        _, found_iter2, via2 = floor.discover(cwd=empty_cwd, home=home)
        assert found_iter2 == good_root / "SOLPS-ITER"
        assert via2 == "~/SOLPS-ITER"
        monkeypatch.delenv("SOLPSTOP", raising=False)

        # Locked launch-dir ./askthedocs-db beside good explicit home -> good one wins
        good_idx = tmp_path / "good_idx"
        make_store(good_idx)
        (good_idx / locate.SUMMARY_NAME).write_text(
            f'{{"schema": "{locate.BUILD_SCHEMA}"}}\n', encoding="utf-8")
        bad_launch = empty_cwd / "askthedocs-db"
        bad_launch.mkdir()
        bad_launch.chmod(0o000)
        try:
            locate.set_index_home(good_idx)
            assert locate.resolve_db() == good_idx / locate.DB_NAME
        finally:
            bad_launch.chmod(0o755)
            locate.set_index_home(None)

        # 6. Unreadable file at end of readable path -> clean StoreValidationError
        (good_idx / locate.SUMMARY_NAME).chmod(0o000)
        try:
            with pytest.raises(locate.StoreValidationError,
                               match="unreadable build manifest"):
                locate.validate_store(good_idx / locate.DB_NAME)
        finally:
            (good_idx / locate.SUMMARY_NAME).chmod(0o644)
    finally:
        locked.chmod(0o755)
        locate.set_index_home(None)


@pytest.mark.skipif(
    os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
    reason="POSIX non-root permissions required",
)
def test_index_build_home_under_locked_ancestor_refuses_in_one_line(
        tmp_path: Path, monkeypatch, capsys):
    """`askthedocs build --home` under a folder at mode 000 answers the
    floor's one line and exits 2 on every Python: never "corpus manifest
    not found" (pathlib answers False from 3.14 on), never a line that
    blames the write (pathlib raises before 3.14)."""
    from askthedocs import cli, locate

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.delenv(floor.REPOS_ENV, raising=False)
    monkeypatch.delenv("SOLPSTOP", raising=False)
    monkeypatch.delenv(locate.HOME_ENV, raising=False)
    monkeypatch.delenv(locate.DB_ENV, raising=False)
    locate.set_index_home(None)
    empty_cwd = tmp_path / "empty_cwd"
    empty_cwd.mkdir()
    monkeypatch.chdir(empty_cwd)

    locked = tmp_path / "locked_parent"
    locked.mkdir()
    idx = locked / "idx"
    locked.chmod(0o000)
    try:
        rc = cli.main(["build", "--home", str(idx)])
        err = capsys.readouterr().err
        assert rc == 2, err
        assert "cannot enter" in err and str(locked) in err, err
        assert "permission denied" in err, err
        assert "not found" not in err and "stands unchanged" not in err
    finally:
        locked.chmod(0o755)
        locate.set_index_home(None)


def test_index_build_home_absent_under_readable_folder_keeps_its_line(
        tmp_path: Path, monkeypatch, capsys):
    """The neighbour: a home that does not exist yet under a readable
    folder keeps the old answer, the manifest's absence with its
    remedy."""
    from askthedocs import cli, locate

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.delenv(floor.REPOS_ENV, raising=False)
    monkeypatch.delenv("SOLPSTOP", raising=False)
    monkeypatch.delenv(locate.HOME_ENV, raising=False)
    monkeypatch.delenv(locate.DB_ENV, raising=False)
    locate.set_index_home(None)
    empty_cwd = tmp_path / "empty_cwd"
    empty_cwd.mkdir()
    monkeypatch.chdir(empty_cwd)

    with pytest.raises(SystemExit) as stopped:
        cli.main(["build", "--home", str(tmp_path / "not-yet")])
    assert isinstance(stopped.value.code, str)
    assert "corpus manifest not found" in stopped.value.code
    assert "cannot enter" not in stopped.value.code


@pytest.mark.skipif(
    os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
    reason="POSIX non-root permissions required",
)
def test_index_build_and_setup_under_locked_ancestor_refuse_before_any_work(
        checkout_factory, tmp_path: Path, monkeypatch, capsys):
    """`askthedocs build --manifest <a manifest kept elsewhere> --home X`
    and `askthedocs setup --home X`, with X under a folder at mode 000,
    answer the floor's one line and exit 2 before any work, on every
    Python: never a sentence that blames the write, never an index
    build that runs to its end first."""
    from askthedocs import cli, locate

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.delenv(floor.REPOS_ENV, raising=False)
    monkeypatch.delenv("SOLPSTOP", raising=False)
    monkeypatch.delenv(locate.HOME_ENV, raising=False)
    monkeypatch.delenv(locate.DB_ENV, raising=False)
    locate.set_index_home(None)
    empty_cwd = tmp_path / "empty_cwd"
    empty_cwd.mkdir()
    monkeypatch.chdir(empty_cwd)
    monkeypatch.setenv(floor.REPOS_ENV, str(checkout_factory()))

    manifest = tmp_path / "shared-manifest.json"
    manifest.write_text("{}\n", encoding="utf-8")
    locked = tmp_path / "locked_parent"
    locked.mkdir()
    idx = locked / "idx"
    locked.chmod(0o000)
    try:
        rc = cli.main(["build", "--manifest", str(manifest), "--home", str(idx)])
        err = capsys.readouterr().err
        assert rc == 2, err
        assert "cannot enter" in err and str(locked) in err, err
        assert "stands unchanged" not in err

        rc = cli.main(["setup", "--home", str(idx)])
        shown = capsys.readouterr()
        assert rc == 2, shown.err
        assert "cannot enter" in shown.err and str(locked) in shown.err
        assert "index build" not in shown.out + shown.err
    finally:
        locked.chmod(0o755)
        locate.set_index_home(None)


@pytest.mark.skipif(
    os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
    reason="POSIX non-root permissions required",
)
def test_locked_folder_is_named_through_a_link(
        tmp_path: Path, monkeypatch, capsys):
    """A home reached through a link whose target sits under a folder
    at mode 000: the line names that folder, never the link's own
    parent (which the user can enter)."""
    from askthedocs import cli, locate

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.delenv(floor.REPOS_ENV, raising=False)
    monkeypatch.delenv("SOLPSTOP", raising=False)
    monkeypatch.delenv(locate.HOME_ENV, raising=False)
    monkeypatch.delenv(locate.DB_ENV, raising=False)
    locate.set_index_home(None)
    empty_cwd = tmp_path / "empty_cwd"
    empty_cwd.mkdir()
    monkeypatch.chdir(empty_cwd)

    locked = tmp_path / "locked_parent"
    (locked / "target" / "idx").mkdir(parents=True)
    link = tmp_path / "link-to-idx"
    link.symlink_to(locked / "target" / "idx")
    locked.chmod(0o000)
    try:
        rc = cli.main(["search", "--home", str(link), "drifts"])
        err = capsys.readouterr().err
        assert rc == 2, err
        assert f"cannot enter {locked} " in err, err
        assert f"cannot enter {tmp_path} " not in err, err
    finally:
        locked.chmod(0o755)
        locate.set_index_home(None)


@pytest.mark.skipif(
    os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
    reason="POSIX non-root permissions required",
)
def test_folder_with_denied_attributes_is_named_itself(
        tmp_path: Path, monkeypatch, capsys):
    """A folder whose own attributes cannot be read (an access control
    list, as on a protected folder of the Mac) while its parent can be
    entered: the line names that folder, not its parent."""
    import subprocess

    from askthedocs import cli, locate

    denied = tmp_path / "denied"
    (denied / "idx").mkdir(parents=True)
    grant = subprocess.run(
        ["chmod", "+a", "everyone deny readattr,search", str(denied)],
        capture_output=True, text=True)
    if grant.returncode != 0:
        pytest.skip("chmod sets no access control list here")
    try:
        home = tmp_path / "home"
        home.mkdir()
        monkeypatch.setenv("HOME", str(home))
        monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
        monkeypatch.delenv(floor.REPOS_ENV, raising=False)
        monkeypatch.delenv("SOLPSTOP", raising=False)
        monkeypatch.delenv(locate.HOME_ENV, raising=False)
        monkeypatch.delenv(locate.DB_ENV, raising=False)
        locate.set_index_home(None)
        empty_cwd = tmp_path / "empty_cwd"
        empty_cwd.mkdir()
        monkeypatch.chdir(empty_cwd)
        rc = cli.main(["build", "--home", str(denied / "idx")])
        err = capsys.readouterr().err
        assert rc == 2, err
        assert f"cannot enter {denied} " in err, err
        assert f"cannot enter {tmp_path} " not in err, err
    finally:
        subprocess.run(["chmod", "-N", str(denied)], capture_output=True)
        locate.set_index_home(None)
