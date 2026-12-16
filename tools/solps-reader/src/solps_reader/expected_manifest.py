"""The expected manifest of the example catalog: the list the catalog
check compares a build with, and the record of what the list was cut
from.

The check (``catalog/check_catalog.sh``) builds the examples from
nothing, writes this list, and requires it to equal the committed list
of the matplotlib it runs with; ``solps-reader catalog recut`` cuts a
committed list again from a build made twice.  Both write the list
through THIS module, so the two sides of the comparison always agree.

The list: every file of the build (its path, size and sha256), the key
counts of the index, and the two counts of the switch sets that the
catalog check asserts (the switches unknown to the inventory and the
switches commented out in the decks): a list made again at another
B2.5 carries them, and nobody edits the check.  A PICTURE (a PNG the
build painted) stands in
the list by its PIXELS: its size is the number of bytes of its decoded
RGBA data and its hash the sha256 of them, because the pixels are the
same on every platform that runs the same matplotlib while the bytes of
the PNG file are not.  Every other file is counted by its bytes.

The record: the B2.5 commit of the checkout the build read (the switch
inventory is built from its sources), the example release (the Zenodo
record the runs Makefile names, and the md5 of each family's archive as
the checksum file beside the example runs says), and the matplotlib the
pictures were painted with.  The pixels depend on the matplotlib
version, so one committed list stands per version: the catalog tree
holds ``expected-manifest.json`` and, for another matplotlib,
``expected-manifest-matplotlib-<version>.json``; each names its version
in its record, and the check takes the list whose record names the
matplotlib it runs with.  When the example release or the matplotlib
moves, the pages and the pictures move with them, and the check fails at
its first stage: it then prints the two records side by side, the list's
and the checkout's.  When B2.5 alone moves, the check builds at the
commit of the list and does not fail.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path

from solps_reader import picture

SCHEMA = "catalog-expected-manifest/4"

#: the two counts of the switch sets a list records, by the names the
#: artifact gives them
SWITCH_COUNTS = {"unknown_to_inventory": "switches_unknown",
                 "commented_out_switches": "switches_commented_out"}

#: the group of the public example runs in every build's index
EXAMPLES_SLUG = "example-runs"

#: the committed lists of a catalog tree: the first, and one more for
#: every other matplotlib version (the version in the file name)
LIST_NAME = "expected-manifest.json"
LIST_PATTERN = "expected-manifest-matplotlib-*.json"


class NoList(Exception):
    """No committed list names the matplotlib version a check runs
    with.  The message is the check's own: it names the lists that
    stand and what to do."""


def load(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def file_list(out: Path) -> list[list]:
    """Every file of the build, in order, as [path, size, sha256]: a
    picture by its pixels (:mod:`solps_reader.picture`), every other
    file by its bytes."""
    files = []
    for p in sorted(Path(out).rglob("*")):
        if not p.is_file() or p.name == ".DS_Store":
            continue
        if picture.is_picture(p):
            data = picture.rgba(p)
            files.append([p.relative_to(out).as_posix(), len(data),
                          hashlib.sha256(data).hexdigest()])
            continue
        b = p.read_bytes()
        files.append([p.relative_to(out).as_posix(), len(b),
                      hashlib.sha256(b).hexdigest()])
    return files


def counts_of(out: Path) -> dict:
    """The key counts of the build's index, and of its switch sets (a
    build without switch sets counts none)."""
    idx = json.loads((Path(out) / "index.json").read_text(encoding="utf-8"))
    ss_path = Path(out) / "switchsets.json"
    try:
        sc = (json.loads(ss_path.read_text(encoding="utf-8")).get("counts")
              if ss_path.is_file() else None) or {}
    except ValueError:
        sc = {}
    return {
        "runs": len(idx["runs"]),
        "deck_comparisons": sum(1 for c in idx.get("comparisons", [])
                                if c.get("deck")),
        "recorded_pairs": sum(1 for c in idx.get("recorded_comparisons", [])
                              if c.get("deck")),
        **{name: sc.get(key, 0) for key, name in SWITCH_COUNTS.items()},
    }


def switch_counts(list_path: Path) -> dict:
    """The two counts of the switch sets that a committed list records.
    ValueError, with the remedy, when the list was cut before the
    counts were recorded."""
    counts = load(list_path).get("counts") or {}
    if any(name not in counts for name in SWITCH_COUNTS.values()):
        raise ValueError(
            f"{Path(list_path).name} records no count of the switches "
            "unknown to the inventory: it was cut before the counts "
            "were recorded. Cut it again: solps-reader catalog recut")
    return {name: counts[name] for name in SWITCH_COUNTS.values()}


def example_families(out: Path) -> list[str]:
    """The families of the build's example runs: the part of a run's
    family that follows the group's name."""
    idx = json.loads((Path(out) / "index.json").read_text(encoding="utf-8"))
    return sorted({r["run_family"].split("/", 1)[1] for r in idx["runs"]
                   if r.get("group") == EXAMPLES_SLUG
                   and "/" in r.get("run_family", "")})


def b2_5_commit(checkout: Path | None) -> str | None:
    """The head of modules/B2.5 in the checkout the build read, or None
    when no checkout stands or git cannot say."""
    if checkout is None:
        return None
    try:
        got = subprocess.run(
            ["git", "-c", "safe.directory=*", "-C",
             str(Path(checkout) / "modules" / "B2.5"),
             "rev-parse", "HEAD"],
            capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    if got.returncode != 0:
        return None
    return got.stdout.strip() or None


def example_release(examples: Path | None, families: list[str]) -> dict:
    """The example release as the folder of the example runs names it:
    the Zenodo record of its Makefile, and the md5 of each family's
    archive from the checksum file beside it.  What is not there is
    None."""
    record: dict = {"zenodo_record": None, "family_archives": {}}
    if examples is None:
        return record
    makefile = Path(examples) / "Makefile"
    if makefile.is_file():
        found = re.search(r"zenodo\.org/records/([0-9]+)",
                          makefile.read_text(encoding="utf-8",
                                             errors="replace"))
        if found:
            record["zenodo_record"] = found.group(1)
    for family in families:
        checksum = Path(examples) / f"{family}.tar.gz.md5"
        words = (checksum.read_text(encoding="utf-8").strip().split()
                 if checksum.is_file() else [])
        record["family_archives"][family] = words[0] if words else None
    return record


def matplotlib_version() -> str:
    import matplotlib
    return matplotlib.__version__


def cut_from(out: Path, examples: Path | None, *,
             cwd: Path | None = None) -> dict:
    """The record of what the build read: the checkout the floor finds
    (the same search the builders made), the example runs, and the
    matplotlib that painted the pictures."""
    from solps_reader import floor
    try:
        _root, iter_path, _via = floor.discover(cwd=cwd)
    except floor.FloorError:
        iter_path = None
    return {"b2_5_commit": b2_5_commit(iter_path),
            "example_release": example_release(examples,
                                               example_families(out)),
            "matplotlib": matplotlib_version()}


def manifest_of(out: Path, examples: Path | None, *,
                cwd: Path | None = None) -> dict:
    """The whole list of one build, with its record."""
    return {"schema": SCHEMA,
            "pictures": "by their pixels: the size of the decoded RGBA "
                        "data and its sha256",
            "cut_from": cut_from(out, examples, cwd=cwd),
            "counts": counts_of(out), "files": file_list(out)}


def text(out: Path, examples: Path | None, *,
         cwd: Path | None = None) -> str:
    """The list as the committed file holds it."""
    return json.dumps(manifest_of(out, examples, cwd=cwd),
                      indent=1, sort_keys=True)


def list_name(version: str) -> str:
    """The file name of a committed list for a matplotlib version that
    has none yet."""
    return f"expected-manifest-matplotlib-{version}.json"


def lists(tree: Path) -> list[tuple[Path, str | None]]:
    """The committed lists a catalog tree holds: (the file, the
    matplotlib version its record names; None for a list cut before
    the version was recorded).  The first list stands first."""
    tree = Path(tree)
    found = [(tree / LIST_NAME)] + sorted(tree.glob(LIST_PATTERN))
    out = []
    for path in found:
        if not path.is_file():
            continue
        try:
            version = (load(path).get("cut_from") or {}).get("matplotlib")
        except ValueError:
            version = None
        out.append((path, version))
    return out


def list_for(tree: Path, version: str) -> Path | None:
    """The committed list whose record names this matplotlib version,
    or None when no list stands for it."""
    for path, named in lists(tree):
        if named == version:
            return path
    return None


def target(tree: Path, version: str) -> Path:
    """The committed list a re-cut writes for this matplotlib version:
    the list whose record names it; else the first list while no
    versioned list stands first (nothing stands yet, or the first list
    was cut before the version was recorded: the re-cut makes it this
    version's list); else a new list of the tree."""
    found = list_for(tree, version)
    if found is not None:
        return found
    standing = lists(tree)
    if not standing or standing[0][1] is None:
        return Path(tree) / LIST_NAME
    return Path(tree) / list_name(version)


def choose(tree: Path, version: str) -> Path:
    """The list a check compares with: the committed list whose record
    names the matplotlib the check runs with.  :class:`NoList` when no
    committed list stands for that version, with the check's message."""
    found = list_for(tree, version)
    if found is not None:
        return found
    standing = lists(tree)
    named = ", ".join(f"{path.name} (matplotlib {v})" for path, v in standing
                      if v) or "none"
    unversioned = sum(1 for _path, v in standing if not v)
    raise NoList(
        f"no committed expected manifest stands for matplotlib {version}: "
        f"the committed lists name {named}"
        + (f", and {unversioned} list(s) cut before the version was recorded"
           if unversioned else "")
        + ". The pictures a build paints depend on the matplotlib "
          "version. Install one of the named versions, or cut a list "
          "for yours: solps-reader catalog recut (the reader's README, "
          "'When B2.5 moves')")


def describe(record: dict | None) -> str:
    """A record in words, for the check's failure message."""
    if not record:
        return "no record (a list cut before records were kept)"
    commit = (record.get("b2_5_commit") or "none")[:8]
    release = record.get("example_release") or {}
    zenodo = release.get("zenodo_record")
    parts = [f"B2.5 {commit}",
             f"the example release of Zenodo record {zenodo}" if zenodo
             else "the example release (no Zenodo record named)"]
    archives = release.get("family_archives") or {}
    if archives:
        parts.append("archives md5 " + ", ".join(
            f"{family} {(md5 or 'none')[:12]}"
            for family, md5 in sorted(archives.items())))
    if record.get("matplotlib"):
        parts.append(f"matplotlib {record['matplotlib']}")
    return ", ".join(parts)


def two_records(old: Path, new: Path) -> str:
    """The list's record beside the checkout's own: what the committed
    list was cut from, and what this checkout reads."""
    return (f"this list was cut from: {describe(load(old).get('cut_from'))}\n"
            f"the checkout reads:     {describe(load(new).get('cut_from'))}")


def changes(old: dict | None, new: dict) -> dict:
    """What differs between two lists, by class: the paths of another
    hash and the same size, of another size, gone, come; whether the
    counts and the record moved."""
    o = {p: (s, h) for p, s, h in (old or {}).get("files", [])}
    n = {p: (s, h) for p, s, h in new["files"]}
    both = o.keys() & n.keys()
    return {"rehashed": sorted(p for p in both if o[p][0] == n[p][0] and o[p][1] != n[p][1]),
            "resized": sorted(p for p in both if o[p][0] != n[p][0]),
            "gone": sorted(o.keys() - n.keys()),
            "came": sorted(n.keys() - o.keys()),
            "counts_moved": (old or {}).get("counts") != new["counts"],
            "record_moved": (old or {}).get("cut_from") != new["cut_from"]}
