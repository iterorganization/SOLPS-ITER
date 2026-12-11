"""The reading check of a catalog build: the B2.5 of the clone beside
the B2.5 the reader was verified with.

``expected-manifest.json`` records the B2.5 commit its list was made
from.  A catalog build always reads the ``modules/B2.5`` of the clone.
When that stands at another commit, the build says so before it
builds: how far apart the two commits stand, which files changed among
the kinds the reader reads, and what the reader reads in each.

The reader reads three kinds of files from ``modules/B2.5``: the
switch documentation (``b2input.xml``), the entities file beside it,
and every Fortran file under ``src``.  The files that changed are
named by these kinds.  A change of the solver's deck reader
(``src/driver/b2mnds.F``) is named on its own: the rules this reader
follows for a deck were written against that file, and only a person
can say whether they still hold.

Nothing here changes a build.  The lines are information for the
person who runs it.  The counts at the commit of the list need a
second copy of ``modules/B2.5`` at that commit
(:mod:`solps_reader.pinned_checkout`), made in a temporary folder and
removed afterwards; when that commit is not on the machine, the lines
say so and give the counts of the clone alone.
"""
from __future__ import annotations

import hashlib
import json
import os
import socket
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from solps_reader import expected_manifest, pinned_checkout, switch_inventory
from solps_reader.pinned_checkout import SUBMODULE, CannotPin

#: the deck reader of the solver, repo-relative
DECK_READER = "src/driver/b2mnds.F"

_PREFIX = SUBMODULE + "/"
_XML = switch_inventory.B2INPUT[len(_PREFIX):]
_ENTITIES = switch_inventory.ENTITIES[len(_PREFIX):]
_SRC = switch_inventory.B2_SRC[len(_PREFIX):] + "/"


def reference_commit(catalog_tree: Path) -> str | None:
    """The B2.5 commit the first list of *catalog_tree* records, or None
    when no list stands or the list names none."""
    try:
        record = expected_manifest.load(
            Path(catalog_tree) / expected_manifest.LIST_NAME).get("cut_from") or {}
    except (OSError, ValueError):
        return None
    commit = record.get("b2_5_commit")
    return commit if isinstance(commit, str) and commit else None


#: nouns whose plural is not the noun with an s
_PLURAL = {"switch": "switches"}


def _plural(n: int, noun: str) -> str:
    """The count with its noun: one switch, 2 switches, 1,922 read sites."""
    if n == 1:
        return f"1 {noun}"
    return f"{n:,} {_PLURAL.get(noun, noun + 's')}"


def _git(*args: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            ["git", "-c", "safe.directory=*", *args], cwd=str(cwd),
            capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return subprocess.CompletedProcess(["git", *args], 1, "", str(exc))


def relation(sub: Path, ref: str, clone: str) -> tuple[str, int] | None:
    """("ahead", n) when the clone is n commits ahead of the commit of
    the list, ("behind", n) when it is n behind, ("other", 0) when
    neither commit contains the other, None when the commit of the list
    is not among the objects of the clone."""
    ahead = _git("rev-list", "--count", f"{ref}..{clone}", cwd=sub)
    if ahead.returncode != 0:
        return None
    behind = _git("rev-list", "--count", f"{clone}..{ref}", cwd=sub)
    if behind.returncode != 0:
        return None
    try:
        a = int(ahead.stdout.strip() or 0)
        b = int(behind.stdout.strip() or 0)
    except ValueError:
        return None
    if a and not b:
        return "ahead", a
    if b and not a:
        return "behind", b
    return "other", 0


def changed_files(sub: Path, ref: str, clone: str) -> list[str] | None:
    """The paths that differ between the two commits, repo-relative, or
    None when the commit of the list is not among the objects of the
    clone."""
    got = _git("diff", "--name-only", ref, clone, cwd=sub)
    return got.stdout.split() if got.returncode == 0 else None


def in_kinds(paths: list[str]) -> str:
    """The changed paths, named by the kinds the reader reads."""
    docs = entities = fortran = other = 0
    deck = False
    for rel in paths:
        if rel == _XML:
            docs += 1
        elif rel == _ENTITIES:
            entities += 1
        elif rel.startswith(_SRC) and \
                Path(rel).suffix in switch_inventory.FORTRAN_EXTS:
            fortran += 1
            deck = deck or rel == DECK_READER
        else:
            other += 1
    parts: list[str] = []
    if docs:
        parts.append("b2input.xml")
    if entities:
        parts.append("the entities file")
    if fortran:
        if deck and fortran == 1:
            parts.append("the deck reader b2mnds.F")
        else:
            parts.append(_plural(fortran, "Fortran file")
                         + (", among them the deck reader b2mnds.F" if deck else ""))
    if other:
        parts.append(_plural(other, "other"))
    if not parts:
        return "none"
    if len(parts) == 1:
        only = parts[0]
        if only in ("b2input.xml", "the entities file",
                    "the deck reader b2mnds.F"):
            return only + " only"
        if only.endswith((" other", " others")):
            return f"none of what this reader reads ({_plural(other, 'other file')})"
        return only
    return f"{_plural(len(paths), 'file')}: " + ", ".join(parts)


def _ref_cache_path(cache_dir: Path, commit: str) -> Path:
    key = hashlib.sha256(
        f"{commit}\n{switch_inventory.SCHEMA}\n"
        f"{switch_inventory.EXTRACTION_VERSION}".encode("utf-8")
    ).hexdigest()[:16]
    return Path(cache_dir) / f"b2_5_ref_{key}.json"


def _read_cached_counts(cache_dir: Path, commit: str) -> dict | None:
    path = _ref_cache_path(cache_dir, commit)
    try:
        rec = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if (isinstance(rec, dict)
            and rec.get("commit") == commit
            and rec.get("twin_schema") == switch_inventory.SCHEMA
            and rec.get("extraction_version")
            == switch_inventory.EXTRACTION_VERSION
            and isinstance(rec.get("counts"), dict)
            and all(k in rec["counts"]
                    for k in ("switches", "documented", "read_sites"))):
        return rec["counts"]
    return None


def _write_cached_counts(cache_dir: Path, commit: str, counts: dict) -> None:
    path = _ref_cache_path(cache_dir, commit)
    tmp = path.with_name(
        f".{path.name}.{socket.gethostname()}.{os.getpid()}.tmp")
    payload = json.dumps({
        "commit": commit,
        "twin_schema": switch_inventory.SCHEMA,
        "extraction_version": switch_inventory.EXTRACTION_VERSION,
        "counts": counts,
    }, indent=1) + "\n"
    try:
        Path(cache_dir).mkdir(parents=True, exist_ok=True)
        tmp.write_text(payload, encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass


def readings_at(iter_path: Path, commit: str, *,
                cache_dir: Path | None = None) -> dict | None:
    """The counts of the inventory built at *commit* of the submodule of
    *iter_path*, through a second checkout in a temporary folder.  None
    when the commit is not on the machine or cannot be read (the network
    is never asked).  When *cache_dir* is given, counts are cached there
    keyed by (*commit*, ``switch_inventory.SCHEMA``,
    ``switch_inventory.EXTRACTION_VERSION``)."""
    if cache_dir is not None:
        cached = _read_cached_counts(cache_dir, commit)
        if cached is not None:
            return cached
    with tempfile.TemporaryDirectory(prefix="b2_5_drift.") as tmp:
        try:
            root = pinned_checkout.pinned_root(iter_path, commit, tmp)
            counts = switch_inventory.inventory(root)["counts"]
        except (CannotPin, ET.ParseError, UnicodeDecodeError,
                StopIteration, ValueError, OSError):
            return None
    if cache_dir is not None:
        _write_cached_counts(cache_dir, commit, counts)
    return counts


def notice(catalog_tree: Path, iter_path: Path, *,
           here: dict | None = None,
           cache_dir: Path | None = None) -> list[str]:
    """The lines of the reading check for the clone at *iter_path*,
    against the B2.5 commit the list of *catalog_tree* records.  Empty
    when the two commits are equal, when no list stands, or when the
    ``modules/B2.5`` of the clone is not a git checkout.  *here* is the
    counts of the inventory of the clone when the caller holds them
    already; they are computed when not."""
    ref = reference_commit(catalog_tree)
    if ref is None:
        return []
    iter_path = Path(iter_path)
    sub = iter_path / SUBMODULE
    clone = expected_manifest.b2_5_commit(iter_path)
    if clone is None or clone == ref:
        return []
    names = f"(expected-manifest.json names {ref[:8]}, this clone {clone[:8]})"
    if here is None:
        here = switch_inventory.inventory(iter_path)["counts"]
    rel = relation(sub, ref, clone)
    if rel is None:
        return [
            "note: modules/B2.5 of this clone is not the one this reader "
            f"was verified with {names}; that commit is not on this machine",
            "  files that changed: not known here",
            "  what the reader reads: "
            f"{_plural(here['switches'], 'switch')}, "
            f"{here['documented']} with a documented default, "
            f"{_plural(here['read_sites'], 'read site')}"]
    kind, n = rel
    where = (f"stands {_plural(n, 'commit')} ahead of" if kind == "ahead"
             else f"stands {_plural(n, 'commit')} behind" if kind == "behind"
             else "is on another line of history than")
    lines = ["note: modules/B2.5 of this clone "
             f"{where} the one this reader was verified with {names}"]
    paths = changed_files(sub, ref, clone) or []
    lines.append(f"  files that changed: {in_kinds(paths)}")
    there = readings_at(iter_path, ref, cache_dir=cache_dir)
    alone = (f"{_plural(here['switches'], 'switch')}, "
             f"{here['documented']} with a documented default, "
             f"{_plural(here['read_sites'], 'read site')}")
    if there is None:
        # the counts of the clone could not be taken: nothing to say
        lines.append(f"  what the reader reads: {alone}")
    else:
        lines.append(
            "  what the reader reads: "
            f"{_plural(there['switches'], 'switch')} there, {here['switches']:,} here "
            f"({there['documented']} and {here['documented']} with a documented default); "
            f"{_plural(there['read_sites'], 'read site')} there, "
            f"{here['read_sites']:,} here")
    if DECK_READER in paths:
        lines.append(f"  the deck reader of the solver changed ({DECK_READER}): "
                     "this reader reads a deck by rules written against that file")
    return lines
