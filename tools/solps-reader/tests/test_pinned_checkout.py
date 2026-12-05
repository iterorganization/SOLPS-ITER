"""A second checkout with its B2.5 at the commit the list names.

A tiny real git repository stands in for ``modules/B2.5``: two
commits, the second one reading one more switch.  The clone is a
folder shaped like SOLPS-ITER whose submodule is a clone of that
repository at the second commit.
"""
import os
import subprocess
from pathlib import Path

import pytest

from solps_reader import floor, pinned_checkout, switch_inventory
from solps_reader.pinned_checkout import CannotPin, pinned_root

_DOCS = "src/documentation"
_XML = f"{_DOCS}/b2input.xml"
_ONE_SWITCH = """\
<modules>
<module name="b2mn.dat">
<switch>
<name>b2abc</name>
<default>1.0</default>
<type>real</type>
<description>a sample switch</description>
</switch>
</module>
</modules>
"""
_F90 = "src/driver/sample.F"


def _git(*args: str, cwd: Path | None = None) -> str:
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
    got = subprocess.run(["git", *args], cwd=None if cwd is None else str(cwd),
                         capture_output=True, text=True, env=env, timeout=120)
    assert got.returncode == 0, got.stderr
    return got.stdout.strip()


def _remote_with_two_commits(tmp: Path) -> Path:
    """A bare repository holding two commits: the first documents one
    switch, the second adds a Fortran file that reads one more."""
    work = tmp / "work"
    _git("init", "-q", str(work))
    _git("checkout", "-q", "-b", "main", cwd=work)
    (work / _DOCS).mkdir(parents=True)
    (work / _XML).write_text(_ONE_SWITCH, encoding="utf-8")
    _git("add", ".", cwd=work)
    _git("commit", "-q", "-m", "one documented switch", cwd=work)
    (work / "src" / "driver").mkdir(parents=True)
    (work / _F90).write_text("      call ipgetc('b2xyz', cv)\n", encoding="utf-8")
    _git("add", ".", cwd=work)
    _git("commit", "-q", "-m", "one more switch read", cwd=work)
    remote = tmp / "remote.git"
    _git("clone", "-q", "--bare", str(work), str(remote))
    return remote


def _commit(remote: Path, which: int) -> str:
    return _git("rev-parse", "main" + "~" * which, cwd=remote)


def _clone_shaped(tmp: Path, remote: Path, at: str, *, depth: int = 0) -> Path:
    """A folder shaped like SOLPS-ITER: its B2.5 is a clone of *remote*
    at *at*; one more submodule stands beside it, never initialized."""
    clone = tmp / "SOLPS-ITER"
    (clone / "modules").mkdir(parents=True)
    (clone / ".gitmodules").write_text('[submodule "modules/B2.5"]\n',
                                       encoding="utf-8")
    (clone / "doc").mkdir()
    (clone / "doc" / "README").write_text("the documentation\n", encoding="utf-8")
    (clone / "modules" / "Eirene").mkdir()
    url = f"file://{remote}" if depth else str(remote)
    args = ["clone", "-q"] + ([f"--depth={depth}"] if depth else []) + [url,
                                                                        str(clone / "modules" / "B2.5")]
    _git(*args)
    _git("checkout", "-q", "--detach", at, cwd=clone / "modules" / "B2.5")
    return clone


def _untouched(clone: Path, before: tuple, what: str) -> None:
    sub = clone / "modules" / "B2.5"
    after = (_git("status", "--porcelain", cwd=sub),
             _git("worktree", "list", cwd=sub),
             _git("rev-parse", "HEAD", cwd=sub),
             tuple(sorted(p.name for p in clone.iterdir())),
             tuple(sorted(p.name for p in (clone / "modules").iterdir())))
    assert after == before, what


def _state(clone: Path) -> tuple:
    sub = clone / "modules" / "B2.5"
    return (_git("status", "--porcelain", cwd=sub),
            _git("worktree", "list", cwd=sub),
            _git("rev-parse", "HEAD", cwd=sub),
            tuple(sorted(p.name for p in clone.iterdir())),
            tuple(sorted(p.name for p in (clone / "modules").iterdir())))


def test_the_second_checkout_stands_at_the_named_commit(tmp_path: Path) -> None:
    remote = _remote_with_two_commits(tmp_path)
    first, second = _commit(remote, 1), _commit(remote, 0)
    clone = _clone_shaped(tmp_path, remote, second)
    before = _state(clone)

    root = pinned_root(clone, first, tmp_path / "scratch")

    copy = root / "modules" / "B2.5"
    assert _git("rev-parse", "HEAD", cwd=copy) == first
    assert (copy / _XML).is_file()
    assert not (copy / _F90).exists()           # the state of the first commit
    # every other entry is a link to the clone's own
    assert (root / ".gitmodules").is_file() and (root / ".gitmodules").resolve() \
        == (clone / ".gitmodules").resolve()
    assert (root / "doc").resolve() == (clone / "doc").resolve()
    assert (root / "modules" / "Eirene").resolve() \
        == (clone / "modules" / "Eirene").resolve()
    assert not (root / ".git").exists()
    # the reader's ladder takes the folder for a checkout
    assert floor.is_checkout(root)
    assert floor._repos_root_at(root) == (root.parent, root)
    # the clone is as it was
    _untouched(clone, before, "the clone changed")


def test_the_reader_reads_the_copy_not_the_clone(tmp_path: Path) -> None:
    remote = _remote_with_two_commits(tmp_path)
    first, second = _commit(remote, 1), _commit(remote, 0)
    clone = _clone_shaped(tmp_path, remote, second)
    assert switch_inventory.inventory(clone)["counts"]["switches"] == 2

    root = pinned_root(clone, first, tmp_path / "scratch")

    assert switch_inventory.inventory(root)["counts"]["switches"] == 1
    assert switch_inventory.inventory(clone)["counts"]["switches"] == 2


def test_a_commit_beyond_the_clone_is_fetched_when_allowed(tmp_path: Path) -> None:
    remote = _remote_with_two_commits(tmp_path)
    first, second = _commit(remote, 1), _commit(remote, 0)
    clone = _clone_shaped(tmp_path, remote, second)
    # a third commit reaches the remote only
    work = tmp_path / "again"
    _git("clone", "-q", str(remote), str(work))
    (work / "more.txt").write_text("more\n", encoding="utf-8")
    _git("add", ".", cwd=work)
    _git("commit", "-q", "-m", "a third commit", cwd=work)
    _git("push", "-q", "origin", "main", cwd=work)
    third = _git("rev-parse", "HEAD", cwd=work)
    before = _state(clone)

    with pytest.raises(CannotPin) as refused:
        pinned_root(clone, third, tmp_path / "scratch-no-network")
    assert "the network was not asked" in refused.value.why

    root = pinned_root(clone, third, tmp_path / "scratch-fetched", fetch=True)
    assert _git("rev-parse", "HEAD", cwd=root / "modules" / "B2.5") == third
    assert (root / "modules" / "B2.5" / "more.txt").is_file()
    _untouched(clone, before, "the fetch wrote in the clone")


def test_a_shallow_submodule_is_made_whole_when_allowed(tmp_path: Path) -> None:
    remote = _remote_with_two_commits(tmp_path)
    first, second = _commit(remote, 1), _commit(remote, 0)
    clone = _clone_shaped(tmp_path, remote, second, depth=1)
    assert (clone / "modules" / "B2.5" / ".git" / "shallow").exists()

    with pytest.raises(CannotPin):
        pinned_root(clone, first, tmp_path / "scratch-no-network")
    root = pinned_root(clone, first, tmp_path / "scratch-fetched", fetch=True)
    assert _git("rev-parse", "HEAD", cwd=root / "modules" / "B2.5") == first


def test_a_commit_nowhere_cannot_be_pinned(tmp_path: Path) -> None:
    remote = _remote_with_two_commits(tmp_path)
    clone = _clone_shaped(tmp_path, remote, _commit(remote, 0))
    nowhere = "0123456789abcdef0123456789abcdef01234567"
    with pytest.raises(CannotPin) as got:
        pinned_root(clone, nowhere, tmp_path / "scratch", fetch=True)
    assert got.value.commit == nowhere
    assert "not among the objects" in got.value.why


def test_something_that_is_not_a_commit_id_is_refused(tmp_path: Path) -> None:
    remote = _remote_with_two_commits(tmp_path)
    clone = _clone_shaped(tmp_path, remote, _commit(remote, 0))
    with pytest.raises(CannotPin) as got:
        pinned_root(clone, "none", tmp_path / "scratch")
    assert got.value.why == "not a commit ID"
    assert pinned_checkout.SUBMODULE == "modules/B2.5"


def test_real_git_submodule_gitfile_pins_cleanly(tmp_path: Path) -> None:
    """A real git superproject with `git submodule add` stores a `.git`
    gitfile inside modules/B2.5 (not a directory); pinned_root handles it
    cleanly without mutating the superproject or submodule."""
    remote = _remote_with_two_commits(tmp_path)
    first, second = _commit(remote, 1), _commit(remote, 0)
    parent = tmp_path / "SOLPS-ITER"
    _git("init", "-q", str(parent))
    _git("checkout", "-q", "-b", "main", cwd=parent)
    _git("-c", "protocol.file.allow=always", "submodule", "add", "-q",
         str(remote), "modules/B2.5", cwd=parent)
    _git("commit", "-q", "-m", "add B2.5 submodule", cwd=parent)
    assert (parent / "modules" / "B2.5" / ".git").is_file()
    before = _state(parent)

    root = pinned_root(parent, first, tmp_path / "scratch")
    assert root == root.resolve()
    assert _git("rev-parse", "HEAD", cwd=root / "modules" / "B2.5") == first
    assert _git("rev-parse", "HEAD", cwd=parent / "modules" / "B2.5") == second
    _untouched(parent, before, "the real submodule parent changed")


def test_non_interactive_git_safe_directory_and_error_wrapping(
        tmp_path: Path, monkeypatch) -> None:
    remote = _remote_with_two_commits(tmp_path)
    first, second = _commit(remote, 1), _commit(remote, 0)
    clone = _clone_shaped(tmp_path, remote, second)

    seen_calls: list[tuple[list[str], dict]] = []
    real_run = subprocess.run

    def spy_run(cmd, **kwargs):
        seen_calls.append((list(cmd), dict(kwargs)))
        return real_run(cmd, **kwargs)

    monkeypatch.setattr(pinned_checkout.subprocess, "run", spy_run)
    root = pinned_root(clone, first, tmp_path / "scratch")
    assert root == root.resolve()
    assert seen_calls
    for cmd, kwargs in seen_calls:
        assert cmd[:3] == ["git", "-c", "safe.directory=*"]
        assert kwargs.get("stdin") is subprocess.DEVNULL
        env = kwargs.get("env") or {}
        assert env.get("GIT_TERMINAL_PROMPT") == "0"
        assert "BatchMode=yes" in env.get("GIT_SSH_COMMAND", "")

    # TimeoutExpired and OSError from subprocess wrap into CannotPin
    def raise_timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(["git"], 900)

    monkeypatch.setattr(pinned_checkout.subprocess, "run", raise_timeout)
    with pytest.raises(CannotPin):
        pinned_root(clone, first, tmp_path / "scratch-timeout")

    # os.symlink OSError (e.g. Windows without privileges) wraps into CannotPin
    monkeypatch.setattr(pinned_checkout.subprocess, "run", real_run)

    def raise_symlink(*args, **kwargs):
        raise OSError("symlink privilege not held")

    monkeypatch.setattr(pinned_checkout.os, "symlink", raise_symlink)
    with pytest.raises(CannotPin) as got:
        pinned_root(clone, first, tmp_path / "scratch-symlink")
    assert "symlink privilege not held" in got.value.why


def test_fallback_direct_commit_fetch_for_unbranched_commit(
        tmp_path: Path) -> None:
    remote = _remote_with_two_commits(tmp_path)
    second = _commit(remote, 0)
    clone = _clone_shaped(tmp_path, remote, second)

    # Push a commit reachable only by a tag (not any branch under refs/heads/*)
    work = tmp_path / "tagwork"
    _git("clone", "-q", str(remote), str(work))
    _git("checkout", "-q", "--detach", second, cwd=work)
    (work / "tagged.txt").write_text("tagged only\n", encoding="utf-8")
    _git("add", ".", cwd=work)
    _git("commit", "-q", "-m", "tagged commit", cwd=work)
    tagged = _git("rev-parse", "HEAD", cwd=work)
    _git("tag", "v-only", cwd=work)
    _git("push", "-q", "origin", "v-only", cwd=work)

    root = pinned_root(clone, tagged, tmp_path / "scratch-tag", fetch=True)
    assert _git("rev-parse", "HEAD", cwd=root / "modules" / "B2.5") == tagged
    assert (root / "modules" / "B2.5" / "tagged.txt").is_file()



def test_a_commit_the_remote_rewrote_away_is_named_with_the_recut(
        tmp_path: Path) -> None:
    """The remote answered and the commit is not there: the message
    says it is gone from the remote's branches and names the re-cut,
    not a connection to make."""
    import subprocess
    work = tmp_path / "work"
    _git("init", "-q", str(work))
    _git("checkout", "-q", "-b", "main", cwd=work)
    (work / _DOCS).mkdir(parents=True)
    (work / _XML).write_text(_ONE_SWITCH, encoding="utf-8")
    _git("add", ".", cwd=work)
    _git("commit", "-q", "-m", "the root", cwd=work)
    remote = tmp_path / "remote.git"
    _git("clone", "-q", "--bare", str(work), str(remote))
    root = _commit(remote, 0)
    # the clone is made while the remote holds the root alone
    clone = _clone_shaped(tmp_path, remote, root)
    # the remote moves on, then its history is rewritten from an
    # unrelated root, and the old objects are pruned
    (work / "src" / "driver").mkdir(parents=True)
    (work / _F90).write_text("      call ipgetc('b2xyz', cv)\n", encoding="utf-8")
    _git("add", ".", cwd=work)
    _git("commit", "-q", "-m", "the commit that will be rewritten away", cwd=work)
    gone = _git("rev-parse", "HEAD", cwd=work)
    _git("push", "-q", str(remote), "main", cwd=work)
    _git("checkout", "-q", "--orphan", "fresh", cwd=work)
    _git("commit", "-q", "-m", "an unrelated history", cwd=work)
    _git("push", "-q", "--force", str(remote), "fresh:main", cwd=work)
    _git("reflog", "expire", "--expire=now", "--all", cwd=remote)
    _git("gc", "-q", "--prune=now", cwd=remote)
    absent = subprocess.run(["git", "-C", str(remote), "cat-file", "-e",
                             gone + "^{commit}"], capture_output=True)
    assert absent.returncode != 0, "the remote still holds the commit"

    with pytest.raises(CannotPin) as got:
        pinned_root(clone, gone, tmp_path / "scratch", fetch=True)
    why = got.value.why
    assert "gone from the remote's branches" in why, why
    assert "solps-reader catalog recut" in why, why
    assert "still not among the objects" in why, why
    assert "failed" not in why, why


def test_no_ask_pass_program_is_ever_run(tmp_path: Path, monkeypatch) -> None:
    """Every git call goes out with no ask-pass program: an empty
    GIT_ASKPASS (first in git's order, naming none), no SSH_ASKPASS,
    core.askPass emptied on the command line and the terminal refused,
    whoever set one in the environment.  Proven on the command the
    module runs; that a real site's program stays unopened follows
    from git's order of look-up."""
    from solps_reader import pinned_checkout
    seen: list[tuple[list[str], dict, int]] = []

    def capture(cmd, **kwargs):
        seen.append((cmd, kwargs["env"], kwargs["timeout"]))
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(pinned_checkout.subprocess, "run", capture)
    monkeypatch.setenv("GIT_ASKPASS", "/nowhere/a-program-that-asks")
    monkeypatch.setenv("SSH_ASKPASS", "/nowhere/another-one")
    monkeypatch.setenv("GIT_TERMINAL_PROMPT", "1")
    pinned_checkout._git("fetch", cwd=tmp_path)
    cmd, env, timeout = seen[0]
    assert env["GIT_ASKPASS"] == ""
    assert "SSH_ASKPASS" not in env
    assert env["GIT_TERMINAL_PROMPT"] == "0"
    assert env["GIT_SSH_COMMAND"] == "ssh -o BatchMode=yes -o ConnectTimeout=10"
    assert "core.askPass=" in cmd and "safe.directory=*" in cmd
    assert "http.connectTimeout=10" in cmd
    assert timeout == 120
