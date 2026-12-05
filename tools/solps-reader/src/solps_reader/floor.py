"""The mandatory floor gate: one doctrine, two packages.

The SOLPS-ITER tools refuse to install or answer without the floor: a
SOLPS-ITER checkout with every submodule initialized, except the one
pinned non-public submodule that nobody can initialize. SOLPS-GUI and
SOLPS-Tutorials are optional legs: cloned means indexed by the
documentation search; absent is tolerated and named on every face,
never fatal.

This module is deliberate twins: askthedocs and solps-reader each ship
a byte-identical copy, so the checks, the wording, and the verdicts
are the same wherever the gate fires. Change both files together or
neither.

Discovery ladder, first match wins and never a guess beyond:

1. a path handed to ``setup`` explicitly (the checkout itself);
2. ``$SOLPS_REPOS_ROOT``: a directory holding SOLPS-ITER, or a
   checkout itself;
3. ``$SOLPSTOP``, the SOLPS-ITER session pointer: the same two shapes;
4. the launch directory and each of its parents (running from inside
   a clone finds that clone);
5. the repos root this package's ``setup`` recorded (the install-time
   fact; a record that no longer resolves simply falls through);
6. ``~/SOLPS-ITER``.

A ``share`` handed to ``recorded_root`` / ``discover`` /
``check_floor`` redirects only where the recorded root is read from
(that directory instead of the per-user package share); callers that
pass none keep today's behavior exactly.

A checkout is recognized by shape, never by name alone: a
``.gitmodules`` file beside a ``modules/`` directory.
"""

from __future__ import annotations

import configparser
import errno
import os
import shlex
import stat
import sys
from dataclasses import dataclass, field
from pathlib import Path

# the shared repos-root variable (a directory holding the sibling
# repos, or a checkout itself); one name so both packages resolve the
# same machine the same way
REPOS_ENV = "SOLPS_REPOS_ROOT"

# the mandatory repository and the optional legs
ITER_REPO = "SOLPS-ITER"
OPTIONAL_REPOS = ("SOLPS-GUI", "SOLPS-Tutorials")

# the submodule excepted from the floor: pinned in the tree but its
# repository is not public, so no one can ever initialize it
EXCEPTED_SUBMODULE = "modules/adas"

# what a declared submodule's folder must hold to count as populated
# from a release when it carries no .git: one folder every release of
# that module has, read from the real checkouts.  A stray file or a
# broken extraction does not pass.  A declared submodule not named
# here keeps the older rule (any non-hidden entry)
TARBALL_CONTENT = {
    "modules/B2.5": "src",
    "modules/Carre": "carre",
    "modules/DivGeo": "src",
    "modules/Eirene": "src",
}

# the install-time repos root: setup writes it beside the index it
# builds (one plain-text absolute path, one line), every later gate
# or freshness check reads it back - the index knows where it was
# born.  Derived from the package name so the byte-identical twins
# each keep their own share; a record that no longer resolves is
# never trusted, the ladder just falls through.
RECORD_NAME = "repos-root"


def _package_share(home: Path) -> Path:
    """This package's per-user share directory (mirrors the index
    placement the setup verb uses)."""
    package = (__package__ or "askthedocs").split(".")[0]
    return Path(home) / ".local" / "share" / package


def ensure_private_dir(path: Path) -> None:
    """Create *path* if absent, setting 0o700 on POSIX on every folder
    this call creates except the shared XDG parents ``~/.local`` and
    ``~/.local/share``.  Preexisting folders keep their mode."""
    target = Path(path)
    if target.exists():
        return
    to_make: list[Path] = []
    cur = target
    while not cur.exists():
        to_make.append(cur)
        parent = cur.parent
        if parent == cur:
            break
        cur = parent
    to_make.reverse()
    try:
        home = Path.home().resolve()
        shared = {home / ".local", home / ".local" / "share"}
    except OSError:
        shared = set()
    target.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        return
    for created in to_make:
        try:
            resolved = created.resolve()
        except OSError:
            resolved = created
        if resolved in shared:
            continue
        try:
            os.chmod(created, 0o700)
        except OSError:
            pass


def record_root(root: Path, *, share: Path | None = None) -> Path:
    """Write the install-time repos root beside this package's index
    (best effort with a loud note: a share too broken to hold one
    line cannot hold the index either, and the caller's real work
    must still run)."""
    share = (_package_share(Path.home()) if share is None
             else Path(share))
    try:
        ensure_private_dir(share)
        record = share / RECORD_NAME
        record.write_text(f"{Path(root).resolve()}\n", encoding="utf-8")
        return record
    except OSError as exc:
        print(f"note: could not record the repos root in {share}: "
              f"{exc}", file=sys.stderr)
        return share / RECORD_NAME


def _recorded_root(home: Path, share: Path | None = None) -> Path | None:
    """The recorded repos root, or None when no readable record
    holds a path.  A given *share* is where the record is read from,
    instead of the per-user package share."""
    base = _package_share(home) if share is None else Path(share)
    try:
        text = (base / RECORD_NAME).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return Path(text) if text else None


def recorded_root(home: Path | None = None, *,
                  share: Path | None = None) -> Path | None:
    """The install-time repos root setup recorded beside the index,
    or None (public read: refusal messages name WHERE setup stood,
    never a guessed path)."""
    return _recorded_root(
        Path.home() if home is None else Path(home), share)

# checkout shape: these two, together, are what the tools index
_GITMODULES = ".gitmodules"
_MODULES_DIR = "modules"


class FloorError(Exception):
    """A loud discovery or gate refusal; the message is ready to
    print and always names the fix."""


class UnreadablePathError(FloorError):
    """A recorded or explicit path sits under a folder the user
    cannot enter (permission denied on stat)."""


def probe_readable(path: Path, *, want: str = "any") -> bool | None:
    """Probe *path* via ``os.stat`` so Python 3.10 to 3.14 behave
    identically under unreadable ancestor folders.

    Returns ``True`` when *path* exists (and matches *want*: ``"any"``,
    ``"dir"``, or ``"file"``), ``False`` when absent or of another type,
    and ``None`` when a folder on the way cannot be entered.
    """
    try:
        st = os.stat(path)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except PermissionError:
        return None
    except OSError as exc:
        if exc.errno in (errno.EACCES, errno.EPERM):
            return None
        return False
    if want == "dir":
        return stat.S_ISDIR(st.st_mode)
    if want == "file":
        return stat.S_ISREG(st.st_mode)
    return True


def _locked_folder(path: Path) -> Path:
    """Walk up from *path* to name the folder whose entry is denied.

    The walk starts from the real path: a link on the way is followed
    by its target, so the folder named is the one the target sits
    under.  A path that cannot be stat'ed under a parent that grants
    search is denied itself (an access control list, a protected
    folder); under a parent without search, the parent is the one to
    name.
    """
    cur = Path(os.path.realpath(path))
    locked = cur
    while True:
        parent = cur.parent
        if parent == cur:
            break
        if probe_readable(parent, want="dir") is None:
            locked = parent
            cur = parent
            continue
        if probe_readable(cur) is None:
            locked = parent if not os.access(parent, os.X_OK) else cur
        break
    return locked


def unreadable_path_message(path: Path, label: str = "path") -> str:
    """One clean line naming the folder that cannot be entered and the
    permission needed."""
    folder = _locked_folder(path)
    return (
        f"error: cannot enter {folder} while checking {label} {path}: "
        "permission denied (execute/search right on the folder is missing; "
        "ask its owner for access or point at a readable folder)"
    )


@dataclass
class SubmoduleLeg:
    """One submodule declared by the checkout."""

    path: str          # repo-relative, e.g. modules/B2.5
    initialized: bool  # a .git sits inside the directory, or it holds
                       # the module's known content without one
    excepted: bool     # the pinned non-public submodule
    readable: bool = True  # False when the directory stands but cannot
                       # be read: the remedy is a permission, never an
                       # initialization


@dataclass
class FloorReport:
    """Everything the gate learned, renderable as status or refusal."""

    root: Path                      # directory holding the sibling repos
    iter_path: Path                 # the SOLPS-ITER checkout itself
    via: str                        # which ladder rung found it
    submodules: list[SubmoduleLeg] = field(default_factory=list)
    optional: list[tuple[str, bool]] = field(default_factory=list)  # (name, present)
    missing: list[tuple[str, Path, str]] = field(default_factory=list)  # (what, where, remedy)

    @property
    def ok(self) -> bool:
        return not self.missing

    @property
    def repos(self) -> dict[str, Path]:
        """SOLPS-ITER plus every optional leg present on disk."""
        out = {ITER_REPO: self.iter_path}
        for name, present in self.optional:
            if present:
                out[name] = self.root / name
        return out


def _checkout_probe(path: Path) -> bool | None:
    """True when *path* is a checkout, False when not, None when a
    folder on the way cannot be entered."""
    gm = probe_readable(path / _GITMODULES, want="file")
    if gm is None:
        return None
    if not gm:
        return False
    md = probe_readable(path / _MODULES_DIR, want="dir")
    if md is None:
        return None
    return md


def is_checkout(path: Path) -> bool:
    """Checkout shape: a .gitmodules file beside a modules/ directory."""
    return _checkout_probe(path) is True


def _repos_root_at_strict(
    candidate: Path, label: str = "checkout",
) -> tuple[Path, Path] | None:
    """Like :func:`_repos_root_at`, but raises :class:`UnreadablePathError`
    when a folder on the way to *candidate* cannot be entered."""
    candidate = Path(candidate)
    direct = _checkout_probe(candidate)
    if direct is None:
        raise UnreadablePathError(unreadable_path_message(candidate, label))
    if direct:
        return candidate.parent, candidate
    nested = candidate / ITER_REPO
    child = _checkout_probe(nested)
    if child is None:
        raise UnreadablePathError(unreadable_path_message(nested, label))
    if child:
        return candidate, nested
    return None


def _repos_root_at(candidate: Path) -> tuple[Path, Path] | None:
    """The sibling-repos root a candidate resolves to, or None.

    Accepts both shapes: a checkout itself (root is its parent), or a
    directory holding the checkout (root is the directory).  Returns
    the root AND the checkout itself: a checkout directory may carry
    ANY name (a clone named SOLPS-ITER_GitHub is still a checkout);
    the caller never re-derives it from the standard sibling name
    (the field bug: a differently-named clone resolved to a phantom
    sibling path that does not exist).
    """
    candidate = Path(candidate)
    if is_checkout(candidate):
        return candidate.parent, candidate
    if is_checkout(candidate / ITER_REPO):
        return candidate, candidate / ITER_REPO
    return None


def declared_submodules(iter_path: Path) -> list[str]:
    """Submodule paths in .gitmodules order (the declaration list).

    Read from the file, not from git: the gate must answer on
    machines without git, and the file is the shape marker anyway.
    Opens explicitly so an unreadable .gitmodules raises OSError
    rather than returning an empty list.
    """
    gm = iter_path / _GITMODULES
    if not gm.is_file():
        return []
    text = gm.read_text(encoding="utf-8", errors="replace")
    parser = configparser.ConfigParser(strict=False, interpolation=None)
    parser.read_string(text)
    paths: list[str] = []
    for section in parser.sections():
        if parser.has_option(section, "path"):
            value = parser.get(section, "path").strip()
            if value:
                paths.append(value)
    return paths


def _ladder_stop(tried: list[str]) -> str:
    lines = [
        "error: no SOLPS-ITER checkout found. It looked, in "
        "order, at:",
        "",
        "  1. the path given to setup",
        f"  2. ${REPOS_ENV} (a directory holding SOLPS-ITER, or a "
        "checkout itself)",
        "  3. $SOLPSTOP (the SOLPS-ITER session pointer, same shapes)",
        "  4. the launch directory and its parents",
        "  5. the repos root this package's setup recorded",
        "  6. ~/SOLPS-ITER",
        "",
    ]
    if tried:
        lines.append("It looked at: " + "; ".join(tried))
        lines.append("")
    lines += [
        "fix: clone the repository with its submodules, then point the "
        "tools at it:",
        "  git clone --recurse-submodules <SOLPS-ITER url>",
        "  <tool> setup /path/to/SOLPS-ITER",
    ]
    return "\n".join(lines)


def discover(explicit: Path | str | None = None, *,
             env: dict[str, str] | None = None,
             home: Path | None = None,
             cwd: Path | None = None,
             share: Path | None = None) -> tuple[Path, Path, str]:
    """Resolve (repos root, SOLPS-ITER path, rung) through the ladder.

    Raises :class:`FloorError` with the ladder-stop message when no
    rung answers, or a named-shape refusal when a rung was given but
    does not resolve to a checkout.  A given *share* redirects only
    the recorded-root rung (the index's own directory).
    """
    env = dict(os.environ) if env is None else dict(env)
    home = Path.home() if home is None else Path(home)
    cwd = Path.cwd() if cwd is None else Path(cwd)
    tried: list[str] = []

    if explicit is not None:
        path = Path(explicit).expanduser()
        resolved = _repos_root_at_strict(path, "checkout")
        if resolved is not None:
            root, iter_path = resolved
            return root, iter_path, "the path given to setup"
        raise FloorError(
            f"error: not a SOLPS-ITER checkout: {path}\n"
            f"       a checkout carries a {_GITMODULES} file beside a "
            f"{_MODULES_DIR}/ directory; the optional sibling repos "
            "sit beside the checkout, not inside it")

    unreadable_hit: UnreadablePathError | None = None

    env_value = env.get(REPOS_ENV)
    if env_value:
        path = Path(env_value).expanduser()
        try:
            resolved = _repos_root_at_strict(path, f"${REPOS_ENV}")
        except UnreadablePathError as exc:
            unreadable_hit = exc
            resolved = None
        if resolved is not None:
            root, iter_path = resolved
            return root, iter_path, f"${REPOS_ENV}"
        tried.append(f"${REPOS_ENV}={path} (not a checkout)")

    # the SOLPS-ITER session's own pointer (clusters export it at the
    # install): an explicit user declaration, ranked under this
    # package's variable and above any directory-shape guessing
    solpstop = env.get("SOLPSTOP")
    if solpstop:
        path = Path(solpstop).expanduser()
        try:
            resolved = _repos_root_at_strict(path, "$SOLPSTOP")
        except UnreadablePathError as exc:
            if unreadable_hit is None:
                unreadable_hit = exc
            resolved = None
        if resolved is not None:
            root, iter_path = resolved
            return root, iter_path, "$SOLPSTOP"
        tried.append(f"$SOLPSTOP={path} (not a checkout)")

    # the launch directory and every parent: running from inside a
    # clone (the tools ship inside it) finds that clone, whatever
    # the clone's directory is named
    for candidate in [cwd, *cwd.parents]:
        resolved = _repos_root_at(candidate)
        if resolved is not None:
            root, iter_path = resolved
            return root, iter_path, \
                f"the launch directory (via {candidate})"

    # the install-time fact: the root setup stood beside when it
    # built this package's index (the index knows where it was born;
    # a moved or deleted corpus falls through, never trusts a stale
    # record)
    recorded = _recorded_root(home, share)
    if recorded is not None:
        try:
            resolved = _repos_root_at_strict(recorded, "recorded checkout")
        except UnreadablePathError as exc:
            if unreadable_hit is None:
                unreadable_hit = exc
            resolved = None
        if resolved is not None:
            root, iter_path = resolved
            return root, iter_path, \
                f"the recorded root {recorded} (setup wrote it)"
        tried.append(f"the recorded root {recorded} (not a checkout)")

    home_clone = home / ITER_REPO
    if is_checkout(home_clone):
        return home, home_clone, "~/SOLPS-ITER"

    if unreadable_hit is not None:
        raise unreadable_hit

    raise FloorError(_ladder_stop(tried))


def _submodule_state(full: Path, path: str) -> tuple[bool, bool]:
    """(present, readable) for a declared submodule directory: present
    when it is initialized (carries a ``.git``) or populated from a
    release without one (holds the module's known content,
    :data:`TARBALL_CONTENT`).  A directory that stands but cannot be
    read is present and not readable: nothing concludes from a
    permission."""
    # the folder is LISTED, never asked through exists(): on Python
    # 3.14 that answers False for a folder nobody may enter, where
    # listing raises on every version
    try:
        with os.scandir(full) as listing:
            names = [entry.name for entry in listing]
    except (FileNotFoundError, NotADirectoryError):
        return False, True
    except OSError:
        return True, False
    if ".git" in names:
        return True, True
    witness = TARBALL_CONTENT.get(path)
    if witness is not None:
        return witness in names, True
    return any(not name.startswith(".") for name in names), True


def _quote_cmd(text: str) -> str:
    if os.name == "nt":
        return f'"{text}"' if " " in text else text
    return shlex.quote(text)


def _display_path(target: Path, iter_path: Path | str | None) -> str:
    if iter_path is not None:
        try:
            anchored = target.parent.resolve() / target.name
            return _quote_cmd(anchored.relative_to(
                Path(iter_path).resolve()).as_posix())
        except (ValueError, OSError):
            pass
    return _quote_cmd(str(target))


def pip_command(iter_path: Path | str | None = None) -> str:
    """The pip beside the interpreter in use (``sys.executable``): the
    command this install can run, whatever its environment is named.
    An environment that sits inside the checkout is named by its path
    from the clone root (the README's ``.venv/bin/pip``); any other,
    by its full path (shell-quoted when it holds spaces).  When the
    interpreter exists on disk with no ``pip`` beside it, names
    ``<python> -m pip`` instead.  Every line that tells an install
    names it, in both packages: the twins keep the spelling one."""
    py = Path(sys.executable)
    pip = py.with_name("pip.exe" if os.name == "nt" else "pip")
    if probe_readable(py) is True and probe_readable(pip) is False:
        return f"{_display_path(py, iter_path)} -m pip"
    return _display_path(pip, iter_path)


def pip_of_this_install() -> str:
    """:func:`pip_command` for the checkout the ladder finds, when
    this environment sits in it; by the full path when no checkout
    answers or the environment is elsewhere."""
    try:
        _root, iter_path, _via = discover()
    except FloorError:
        iter_path = None
    return pip_command(iter_path)


def check(root: Path, iter_path: Path, via: str) -> FloorReport:
    """Run the floor checks over a resolved checkout.

    Every declared submodule must be initialized (a ``.git`` inside
    its directory) or populated from a release (the module's known
    content inside its directory), except the pinned non-public
    submodule. Empty directories and stray files are refused. A
    directory that cannot be read is refused with the permission as
    its remedy. Optional legs are reported present or absent, never
    refused.
    """
    report = FloorReport(root=Path(root), iter_path=Path(iter_path), via=via)
    if not is_checkout(report.iter_path):
        # the checkout shape is the gate's premise: without this guard
        # an absent declarations file reads as no declarations and a
        # phantom path passes vacuously (the field bug: the build then
        # crashed deep inside with a raw traceback)
        report.missing.append((
            "SOLPS-ITER checkout", report.iter_path,
            "point at a checkout carrying a .gitmodules file beside a "
            "modules/ directory, submodules initialized"))
    try:
        declared = declared_submodules(report.iter_path)
    except OSError:
        gm = report.iter_path / _GITMODULES
        report.missing.append((
            f"{_GITMODULES} (present, not readable)", gm,
            "this file stands but cannot be read: what is missing is "
            "the right to read it (a permission). Ask who owns the "
            "checkout, or make a checkout of your own"))
        declared = []
    for path in declared:
        full = report.iter_path / path
        excepted = path == EXCEPTED_SUBMODULE
        present, readable = _submodule_state(full, path)
        report.submodules.append(
            SubmoduleLeg(path=path, initialized=present,
                         excepted=excepted, readable=readable))
        if not excepted and not readable:
            report.missing.append((
                f"{path} (present, not readable)", full,
                "this folder stands but cannot be read: what is missing "
                "is the right to read it (a permission), not its "
                "initialization. Ask who owns the checkout, or make a "
                "checkout of your own"))
        elif not excepted and not present:
            report.missing.append((
                path, full, f"git submodule update --init {path}"))
    for name in OPTIONAL_REPOS:
        report.optional.append(
            (name, probe_readable(report.root / name, want="dir") is True))
    return report


def check_floor(explicit: Path | str | None = None, *,
                env: dict[str, str] | None = None,
                home: Path | None = None,
                cwd: Path | None = None,
                share: Path | None = None) -> FloorReport:
    """Discover the checkout and run the floor checks in one call."""
    root, iter_path, via = discover(explicit, env=env, home=home,
                                    cwd=cwd, share=share)
    return check(root, iter_path, via)


def format_report(report: FloorReport) -> str:
    """The status block `setup` prints when the floor holds."""
    lines = [
        f"SOLPS-ITER checkout: {report.iter_path}  (found via {report.via})",
        "submodules:",
    ]
    for leg in report.submodules:
        if leg.excepted:
            lines.append(f"  {leg.path:<18} excepted (pinned non-public "
                         "submodule; nobody can initialize it)")
        elif not leg.readable:
            lines.append(f"  {leg.path:<18} NOT READABLE")
        else:
            lines.append(f"  {leg.path:<18} "
                         + ("initialized" if leg.initialized else "NOT INITIALIZED"))
    lines.append("optional legs:")
    for name, present in report.optional:
        state = "present" if present else "absent (optional; not indexed on this machine)"
        lines.append(f"  {name:<18} {state}")
    lines.append("floor: complete" if report.ok else "floor: INCOMPLETE")
    return "\n".join(lines)


def format_refusal(report: FloorReport) -> str:
    """The refusal block every gate prints when the floor fails.

    Names each missing piece with its one-line remedy; nothing was
    built or changed.
    """
    lines = [
        "error: the floor is incomplete: the tools refuse to work "
        "without a SOLPS-ITER checkout whose submodules are "
        "initialized. Missing:",
        "",
    ]
    for what, where, remedy in report.missing:
        lines.append(f"  {what} at {where}")
        lines.append(f"         remedy: {remedy}")
    lines += [
        "",
        f"(the pinned non-public submodule {EXCEPTED_SUBMODULE} is "
        "excepted and never required)",
        "nothing was built or changed.",
    ]
    return "\n".join(lines)
