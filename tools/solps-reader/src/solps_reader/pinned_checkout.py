"""A second checkout for a check: the clone as it stands, with its B2.5
at another commit.

``expected-manifest.json`` names the B2.5 commit it was made from.
When the ``modules/B2.5`` of a clone stands at another commit, the
catalog check must still build at the named one: its comparison holds
only at the inputs the list names.  This module makes that possible
without touching the clone.

The second checkout is a folder under a scratch folder.  Every entry
of the clone is a link there, except ``modules``, which is a real
folder of links, and ``modules/B2.5``, which is a second copy of the
submodule at the named commit.  The copy shares the objects of the
submodule: it reads them where they stand and writes nothing beside
itself.  When the named commit is not among them, it is fetched from
the remote of the submodule, when the caller allows the network.  The
reader's checkout ladder takes the folder for a checkout:
``.gitmodules`` is a file there and ``modules`` a folder.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

#: the one submodule whose commit the expected manifest records
SUBMODULE = "modules/B2.5"

#: the folder of the copy inside the second checkout
_NAME = "B2.5"


class CannotPin(Exception):
    """The second checkout could not stand at the named commit.  The
    message names the commit and says what failed."""

    def __init__(self, commit: str, why: str):
        super().__init__(
            f"cannot stand a second copy of {SUBMODULE} at {commit}: {why}")
        self.commit = commit
        self.why = why


def _git(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env.setdefault("GIT_SSH_COMMAND",
                   "ssh -o BatchMode=yes -o ConnectTimeout=10")
    # no ask-pass program runs, whoever named one: an empty GIT_ASKPASS
    # stands first in git's order and names none (the site's
    # core.askPass and SSH_ASKPASS are never reached; core.askPass is
    # emptied on the command line besides), and the terminal is
    # refused above
    env["GIT_ASKPASS"] = ""
    env.pop("SSH_ASKPASS", None)
    cmd = [
        "git", "-c", "safe.directory=*", "-c", "core.askPass=",
        "-c", "http.connectTimeout=10", *args,
    ]
    try:
        return subprocess.run(
            cmd,
            cwd=None if cwd is None else str(cwd),
            stdin=subprocess.DEVNULL,
            capture_output=True, text=True, env=env, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return subprocess.CompletedProcess(cmd, 1, "", str(exc))


def _has(repo: Path, commit: str) -> bool:
    """True when *commit* names a commit among the objects of *repo*."""
    return _git("cat-file", "-e", f"{commit}^{{commit}}",
                cwd=repo).returncode == 0


def _fetch_the_remote(copy: Path, sub: Path, commit: str) -> bool:
    """Bring the history of the submodule's remote into the copy.  A
    shallow copy is made whole first: a plain fetch stops at its
    boundary and never reaches an older commit.  Falls back to fetching
    the commit ID directly when branch heads do not reach it.  Returns
    True when the remote answered (its branch heads, or the commit,
    were fetched), False when it did not."""
    remote = _git("remote", "get-url", "origin", cwd=sub)
    url = remote.stdout.strip() if remote.returncode == 0 else ""
    if not url:
        raise CannotPin(commit, "the submodule names no remote to fetch from")
    shallow = (copy / ".git" / "shallow").exists()
    args = ["fetch", "--quiet"] + (["--unshallow"] if shallow else []) + [
        url, "+refs/heads/*:refs/remotes/origin/*"]
    got = _git(*args, cwd=copy)
    answered = got.returncode == 0
    if not _has(copy, commit):
        direct = _git("fetch", "--quiet", url, commit, cwd=copy)
        if direct.returncode == 0:
            answered = True
        elif not answered:
            detail = direct.stderr.strip() or got.stderr.strip()
            raise CannotPin(
                commit,
                f"the fetch from the remote of the submodule failed: {detail}")
    return answered


def pinned_root(iter_path: Path | str, commit: str, scratch: Path | str, *,
                fetch: bool = False) -> Path:
    """The second checkout of *iter_path* with its ``modules/B2.5`` at
    *commit*, made under *scratch*.  Nothing in the clone is written.

    *fetch* allows the network when the commit is not among the
    objects of the submodule.  Raises :class:`CannotPin` when the copy
    cannot stand at the commit.  The caller removes the scratch folder.
    """
    iter_path = Path(iter_path).resolve()
    sub = iter_path / SUBMODULE
    if not sub.is_dir():
        raise CannotPin(commit, f"{sub} is not a folder")
    if not commit or len(commit) < 7 or any(c not in "0123456789abcdef"
                                            for c in commit.lower()):
        raise CannotPin(commit, "not a commit ID")
    try:
        scratch_resolved = Path(scratch).resolve()
        root = scratch_resolved / iter_path.name
        (root / "modules").mkdir(parents=True)
        for entry in sorted(iter_path.iterdir()):
            if entry.name in (".git", "modules"):
                continue
            os.symlink(entry, root / entry.name,
                       target_is_directory=entry.is_dir())
        for entry in sorted((iter_path / "modules").iterdir()):
            if entry.name == _NAME:
                continue
            os.symlink(entry, root / "modules" / entry.name,
                       target_is_directory=entry.is_dir())
    except OSError as exc:
        raise CannotPin(
            commit, f"cannot assemble temporary checkout: {exc}") from exc
    copy = root / SUBMODULE
    got = _git("clone", "--quiet", "--shared", "--no-checkout",
               str(sub), str(copy))
    if got.returncode != 0:
        raise CannotPin(commit, f"git clone of the submodule failed: "
                                 f"{got.stderr.strip()}")
    answered = False
    if not _has(copy, commit) and fetch:
        answered = _fetch_the_remote(copy, sub, commit)
    if not _has(copy, commit):
        if answered:
            raise CannotPin(
                commit,
                "the remote of the submodule answered, and the commit is "
                "still not among the objects of this clone: it is gone "
                "from the remote's branches (a rewritten history, or a "
                "commit that never was there). Cut the expected manifest "
                "again at the commit your modules/B2.5 pins (solps-reader "
                "catalog recut, the reader README's 'When B2.5 moves')")
        raise CannotPin(
            commit, "the commit is not among the objects of this clone"
            + ("" if fetch else " and the network was not asked"))
    got = _git("checkout", "--quiet", "--detach", commit, cwd=copy)
    if got.returncode != 0:
        raise CannotPin(commit, f"git checkout failed: {got.stderr.strip()}")
    return root.resolve()
