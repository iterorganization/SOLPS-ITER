"""Cut a committed expected manifest again, from a build made twice.

``solps-reader catalog recut`` is the maintainer's act when a change
moves what the catalog builds: a change in the catalog or reader tools,
a new matplotlib version, or an example-run release you adopt.  It builds the
example catalog from nothing twice with the catalog check's own builders
and flags, requires the two lists to be the same bytes, writes the
committed expected manifest of the matplotlib it runs with, with its
record (:mod:`solps_reader.expected_manifest`), and prints what changed
against the old list.  ``--dry`` shows all of it and leaves the
committed list alone (the two builds stand in the catalog tree's out/,
where the check builds too).  When the two builds differ the list is
not written: a list is cut from a build proven twice only.

The builders print their own lines; they are shown only when one of
them fails (its last lines), so that the verdict reads alone.
"""
from __future__ import annotations

import difflib
import json
import shutil
import subprocess
import sys
from pathlib import Path

from solps_reader import catalog_sources, expected_manifest

#: the four builders, in the catalog check's order
STEPS = ("build_diff_decks.py", "build_manifests.py",
         "build_switchsets.py", "build_catalog.py")

#: how many changed files are named
NAMED = 10


def _build_once(tree: Path, out: Path, group: list[str],
                sources: Path | None) -> tuple[bool, str]:
    """One build from nothing into ``out``: every builder with the
    check's own flags, plus ``group`` (the examples alone, or the
    one-shot groups of a test) and ``--out``; the site builder takes
    ``--out`` alone (it reads the out tree the three before it wrote).
    True when every builder ended with 0; else the builder that failed
    and its last lines."""
    shutil.rmtree(out, ignore_errors=True)
    for script in STEPS:
        cmd = [sys.executable, str(tree / script)]
        if script == "build_diff_decks.py":
            cmd += ["--recorded", "--user-families"]
        if script != "build_catalog.py":
            cmd += [*group]
            if sources is not None:
                cmd += ["--sources", str(sources)]
        cmd += ["--out", str(out)]
        proc = subprocess.run(cmd, cwd=str(tree), capture_output=True,
                              text=True, env=catalog_sources.builder_env())
        if proc.returncode != 0:
            tail = (proc.stderr or proc.stdout).strip().splitlines()[-6:]
            return False, (f"FAIL: the build stopped at {script} "
                           f"(exit {proc.returncode}):\n"
                           + "\n".join("  " + line for line in tail))
    return True, ""


def _version_of(old_text: str | None) -> str | None:
    """The matplotlib a committed list names in its record."""
    if old_text is None:
        return None
    try:
        return (json.loads(old_text).get("cut_from") or {}).get("matplotlib")
    except ValueError:
        return None


def _report(name: str, old_text: str | None, new_text: str, say) -> None:
    """What the new list holds against the committed one."""
    if old_text is None:
        say(f"no committed list stood at {name}: this is the first cut")
        return
    version = _version_of(old_text)
    named = (f"{name} (matplotlib {version})" if version else
             f"{name} (a list cut before the matplotlib was recorded)")
    if old_text.rstrip("\n") == new_text:
        say(f"against the committed list {named}: the same bytes, "
            "nothing to cut")
        return
    old, new = json.loads(old_text), json.loads(new_text)
    moved = expected_manifest.changes(old, new)
    say(f"against the committed list {named}: "
        f"{len(moved['rehashed'])} files of another hash, "
        f"{len(moved['resized'])} of another size, "
        f"{len(moved['gone'])} gone, {len(moved['came'])} new"
        + ("; the counts moved" if moved["counts_moved"] else "")
        + ("; the record moved" if moved["record_moved"] else ""))
    changed = (moved["rehashed"] + moved["resized"] + moved["gone"]
               + moved["came"])
    for path in changed[:NAMED]:
        say(f"  {path}")
    if len(changed) > NAMED:
        say(f"  ... and {len(changed) - NAMED} more")
    if moved["record_moved"]:
        say(f"  the record was: "
            f"{expected_manifest.describe(old.get('cut_from'))}")


def recut(tree: Path, expected: Path | None = None, *,
          out: Path | None = None, group: list[str] | None = None,
          sources: Path | None = None, examples: Path | None = None,
          dry: bool = False, say=print) -> int:
    """Build twice from nothing, require the same list twice, write the
    committed list.  ``expected`` names the list to write; None (the
    command's own call) is :func:`expected_manifest.target` for the
    matplotlib this Python runs with.  ``group`` is the builders' own
    run-set flags: the
    examples alone by default (the catalog check's build); a test hands
    its own groups.  ``examples`` is the folder of the example runs the
    builders read, for the record (None when a test has none).  Exit 0
    when the list was cut or shown; 2 when nothing was written: a
    builder failed, or the two builds differ."""
    tree = Path(tree)
    if expected is None:
        expected = expected_manifest.target(
            tree, expected_manifest.matplotlib_version())
    expected = Path(expected)
    out = Path(out) if out is not None else tree / "out"
    group = ["--examples-only"] if group is None else list(group)
    lists: list[str] = []
    for number in (1, 2):
        ok, why = _build_once(tree, out, group, sources)
        if not ok:
            say(why)
            return 2
        lists.append(expected_manifest.text(out, examples, cwd=tree))
        say(f"build {number} of 2 from nothing: done "
            f"({len(json.loads(lists[-1])['files'])} files)")
    if lists[0] != lists[1]:
        say("FAIL: the two builds differ; the committed list was not "
            "written (a list is cut from a build proven twice only)")
        diff = difflib.unified_diff(lists[0].splitlines(),
                                    lists[1].splitlines(),
                                    "build 1", "build 2", lineterm="")
        for line in list(diff)[2:30]:
            say("  " + line)
        return 2
    new = json.loads(lists[0])
    say(f"the checkout reads: {expected_manifest.describe(new['cut_from'])}")
    old_text = (expected.read_text(encoding="utf-8")
                if expected.is_file() else None)
    _report(expected.name, old_text, lists[0], say)
    if dry:
        say("--dry: the committed list was not written (the two builds "
            "stand in the catalog tree's out/)")
        return 0
    if old_text is not None and old_text.rstrip("\n") == lists[0]:
        say("nothing to write")
        return 0
    expected.write_text(lists[0] + "\n", encoding="utf-8")
    say(f"written: {expected}")
    say("commit it: the catalog check compares every build with this file")
    return 0
