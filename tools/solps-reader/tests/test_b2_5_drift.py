"""The reading check of a catalog build: what it says when the B2.5 of
the clone is not the one the expected manifest records, and what the
builder says when the switch documentation can no longer be read.

A tiny real git repository stands in for ``modules/B2.5``: one commit
documents one switch, a second reads one more; branches from the first
change only the switch documentation, only the deck reader, or only a
file the reader never reads.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from solps_reader import b2_5_drift, floor, switch_inventory

CATALOG = Path(__file__).resolve().parents[1] / "catalog"
sys.path.insert(0, str(CATALOG))
import build_switchsets  # noqa: E402

_DOCS = "src/documentation"
_XML = f"{_DOCS}/b2input.xml"
_ENT = f"{_DOCS}/xhtml-symbol.ent"
_ONE = """\
<modules>
<module name="b2mn.dat">
<switch>
<name>b2abc</name>
<default>1.0</default>
</switch>
</module>
</modules>
"""
_TWO = _ONE.replace("</module>", """\
<switch>
<name>b2def</name>
<default>2.0</default>
</switch>
</module>
""")


def _git(*args: str, cwd: Path | None = None) -> str:
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
    got = subprocess.run(["git", *args], cwd=None if cwd is None else str(cwd),
                         capture_output=True, text=True, env=env, timeout=120)
    assert got.returncode == 0, got.stderr
    return got.stdout.strip()


def _remote(tmp: Path) -> tuple[Path, dict[str, str]]:
    """A bare repository and the commits the tests name."""
    work = tmp / "work"
    _git("init", "-q", str(work))
    _git("checkout", "-q", "-b", "main", cwd=work)
    (work / _DOCS).mkdir(parents=True)
    (work / _XML).write_text(_ONE, encoding="utf-8")
    _git("add", ".", cwd=work)
    _git("commit", "-q", "-m", "one documented switch", cwd=work)
    c1 = _git("rev-parse", "HEAD", cwd=work)
    (work / "src" / "driver").mkdir(parents=True)
    (work / "src" / "driver" / "sample.F").write_text(
        "      call ipgetc('b2xyz', cv)\n", encoding="utf-8")
    _git("add", ".", cwd=work)
    _git("commit", "-q", "-m", "one more switch read", cwd=work)
    c2 = _git("rev-parse", "HEAD", cwd=work)
    _git("checkout", "-q", "-b", "xml", c1, cwd=work)
    (work / _XML).write_text(_TWO, encoding="utf-8")
    _git("commit", "-q", "-am", "the documentation changes", cwd=work)
    xml = _git("rev-parse", "HEAD", cwd=work)
    _git("checkout", "-q", "-b", "deck", c1, cwd=work)
    (work / "src" / "driver").mkdir(parents=True, exist_ok=True)
    (work / "src" / "driver" / "b2mnds.F").write_text(
        "* the deck reader\n", encoding="utf-8")
    _git("add", ".", cwd=work)
    _git("commit", "-q", "-m", "the deck reader changes", cwd=work)
    deck = _git("rev-parse", "HEAD", cwd=work)
    _git("checkout", "-q", "-b", "other", c1, cwd=work)
    (work / "other.txt").write_text("nothing the reader reads\n", encoding="utf-8")
    _git("add", ".", cwd=work)
    _git("commit", "-q", "-m", "another file", cwd=work)
    other = _git("rev-parse", "HEAD", cwd=work)
    _git("checkout", "-q", "-b", "entities", c1, cwd=work)
    (work / _ENT).write_text("<!ENTITY nbsp \"&#160;\">\n", encoding="utf-8")
    _git("add", ".", cwd=work)
    _git("commit", "-q", "-m", "the entities file", cwd=work)
    entities = _git("rev-parse", "HEAD", cwd=work)
    _git("checkout", "-q", "main", cwd=work)
    remote = tmp / "remote.git"
    _git("clone", "-q", "--bare", str(work), str(remote))
    return remote, {"c1": c1, "c2": c2, "xml": xml, "deck": deck,
                    "other": other, "entities": entities}


def _clone(tmp: Path, remote: Path, commit: str, *, depth: int = 0) -> Path:
    """A folder shaped like SOLPS-ITER whose B2.5 is a clone of *remote*
    at *commit*."""
    checkout = tmp / "repos" / "SOLPS-ITER"
    (checkout / "modules").mkdir(parents=True, exist_ok=True)
    (checkout / ".gitmodules").write_text(
        '[submodule "B2.5"]\n\tpath = modules/B2.5\n\turl = ../B2.5.git\n',
        encoding="utf-8")
    url = f"file://{remote}" if depth else str(remote)
    _git(*(["clone", "-q"] + ([f"--depth={depth}"] if depth else [])
          + [url, str(checkout / "modules" / "B2.5")]))
    _git("checkout", "-q", "--detach", commit, cwd=checkout / "modules" / "B2.5")
    return checkout


def _tree(tmp: Path, commit: str | None) -> Path:
    """A catalog folder whose expected manifest records *commit*."""
    tree = tmp / "catalog"
    tree.mkdir(exist_ok=True)
    record = {"b2_5_commit": commit} if commit else {}
    (tree / "expected-manifest.json").write_text(
        json.dumps({"cut_from": record}), encoding="utf-8")
    return tree


def _names(ref: str, clone: str) -> str:
    return f"(expected-manifest.json names {ref[:8]}, this clone {clone[:8]})"


def test_no_list_and_an_equal_commit_print_nothing(tmp_path: Path) -> None:
    remote, c = _remote(tmp_path)
    checkout = _clone(tmp_path, remote, c["c2"])
    assert b2_5_drift.notice(tmp_path / "no-catalog", checkout) == []
    assert b2_5_drift.notice(_tree(tmp_path, None), checkout) == []
    assert b2_5_drift.notice(_tree(tmp_path, c["c2"]), checkout) == []


def test_a_clone_ahead_of_the_list(tmp_path: Path) -> None:
    remote, c = _remote(tmp_path)
    checkout = _clone(tmp_path, remote, c["c2"])
    lines = b2_5_drift.notice(_tree(tmp_path, c["c1"]), checkout)
    assert lines == [
        "note: modules/B2.5 of this clone stands 1 commit ahead of the one "
        "this reader was verified with " + _names(c["c1"], c["c2"]),
        "  files that changed: 1 Fortran file",
        "  what the reader reads: 1 switch there, 2 here "
        "(1 and 1 with a documented default); 0 read sites there, 1 here"]


def test_a_clone_behind_the_list(tmp_path: Path) -> None:
    remote, c = _remote(tmp_path)
    checkout = _clone(tmp_path, remote, c["c1"])
    lines = b2_5_drift.notice(_tree(tmp_path, c["c2"]), checkout)
    assert lines[0] == (
        "note: modules/B2.5 of this clone stands 1 commit behind the one "
        "this reader was verified with " + _names(c["c2"], c["c1"]))
    assert lines[2] == (
        "  what the reader reads: 2 switches there, 1 here "
        "(1 and 1 with a documented default); 1 read site there, 0 here")


def test_another_line_of_history(tmp_path: Path) -> None:
    remote, c = _remote(tmp_path)
    checkout = _clone(tmp_path, remote, c["xml"])
    lines = b2_5_drift.notice(_tree(tmp_path, c["c2"]), checkout)
    assert lines[0] == (
        "note: modules/B2.5 of this clone is on another line of history "
        "than the one this reader was verified with " + _names(c["c2"], c["xml"]))
    assert lines[1] == "  files that changed: 2 files: b2input.xml, 1 Fortran file"


def test_only_the_switch_documentation_changed(tmp_path: Path) -> None:
    remote, c = _remote(tmp_path)
    checkout = _clone(tmp_path, remote, c["xml"])
    lines = b2_5_drift.notice(_tree(tmp_path, c["c1"]), checkout)
    assert lines[1] == "  files that changed: b2input.xml only"
    assert lines[2] == (
        "  what the reader reads: 1 switch there, 2 here "
        "(1 and 2 with a documented default); 0 read sites there, 0 here")
    assert len(lines) == 3


def test_the_deck_reader_changed_is_named_on_its_own(tmp_path: Path) -> None:
    remote, c = _remote(tmp_path)
    checkout = _clone(tmp_path, remote, c["deck"])
    lines = b2_5_drift.notice(_tree(tmp_path, c["c1"]), checkout)
    assert lines[1] == "  files that changed: the deck reader b2mnds.F only"
    assert lines[3] == (
        "  the deck reader of the solver changed (src/driver/b2mnds.F): "
        "this reader reads a deck by rules written against that file")


def test_files_the_reader_never_reads(tmp_path: Path) -> None:
    remote, c = _remote(tmp_path)
    checkout = _clone(tmp_path, remote, c["other"])
    lines = b2_5_drift.notice(_tree(tmp_path, c["c1"]), checkout)
    assert lines[1] == "  files that changed: none of what this reader reads (1 other file)"
    checkout = _clone(tmp_path / "again", remote, c["entities"])
    lines = b2_5_drift.notice(_tree(tmp_path, c["c1"]), checkout)
    assert lines[1] == "  files that changed: the entities file only"


def test_a_commit_not_on_the_machine(tmp_path: Path) -> None:
    remote, c = _remote(tmp_path)
    # a shallow clone holds the tip only: the commit of the list is gone
    checkout = _clone(tmp_path, remote, c["c2"], depth=1)
    assert b2_5_drift.relation(checkout / "modules" / "B2.5", c["c1"], c["c2"]) is None
    lines = b2_5_drift.notice(_tree(tmp_path, c["c1"]), checkout)
    assert lines == [
        "note: modules/B2.5 of this clone is not the one this reader was "
        "verified with " + _names(c["c1"], c["c2"])
        + "; that commit is not on this machine",
        "  files that changed: not known here",
        "  what the reader reads: 2 switches, 1 with a documented default, "
        "1 read site"]


def test_thousands_carry_their_comma() -> None:
    assert b2_5_drift._plural(1922, "read site") == "1,922 read sites"
    assert b2_5_drift._plural(1922, "switch") == "1,922 switches"
    assert b2_5_drift._plural(1, "commit") == "1 commit"
    assert b2_5_drift._plural(12, "other") == "12 others"


def test_a_checkout_that_is_not_git_prints_nothing(tmp_path: Path) -> None:
    plain = tmp_path / "SOLPS-ITER"
    (plain / "modules" / "B2.5" / _DOCS).mkdir(parents=True)
    (plain / "modules" / "B2.5" / _XML).write_text(_ONE, encoding="utf-8")
    assert b2_5_drift.notice(_tree(tmp_path, "a" * 40), plain) == []


# -- the switch documentation that can no longer be read ---------------

def _b2input(root: Path) -> Path:
    return root / "SOLPS-ITER" / "modules" / "B2.5" / _DOCS / "b2input.xml"


def _submodule(root: Path) -> Path:
    return root / "SOLPS-ITER" / "modules" / "B2.5"


def test_a_module_with_no_switch_is_not_a_defect(checkout_factory, tmp_path,
                                                 monkeypatch) -> None:
    root = checkout_factory()
    monkeypatch.setenv(floor.REPOS_ENV, str(root))
    _inv, status = build_switchsets.ensure_inventory(tmp_path / "inv")
    assert status.startswith("switch inventory: built from")
    assert status.endswith("(0 switches)")


def test_broken_xml_is_named(checkout_factory, tmp_path, monkeypatch) -> None:
    root = checkout_factory()
    monkeypatch.setenv(floor.REPOS_ENV, str(root))
    _b2input(root).write_text("<modules>\n<module name=\"b2mn.dat\">\n"
                              "<switch>\n", encoding="utf-8")
    with pytest.raises(build_switchsets.InventoryMissing) as got:
        build_switchsets.ensure_inventory(tmp_path / "inv")
    assert got.value.reason == (f"{switch_inventory.B2INPUT} is not "
                                "well-formed XML (line 4, column 0)")
    assert got.value.remedy == "the file is broken in this checkout"


def test_a_renamed_module_is_named(checkout_factory, tmp_path, monkeypatch) -> None:
    root = checkout_factory()
    monkeypatch.setenv(floor.REPOS_ENV, str(root))
    _b2input(root).write_text(
        "<modules>\n<module name=\"b2mn.xml\">\n<switch>\n<name>a</name>\n"
        "</switch>\n</module>\n</modules>\n", encoding="utf-8")
    with pytest.raises(build_switchsets.InventoryMissing) as got:
        build_switchsets.ensure_inventory(tmp_path / "inv")
    assert got.value.reason.endswith("holds no module named b2mn.dat")
    assert "newer version of solps-reader" in got.value.remedy


def test_a_renamed_switch_element_is_named(checkout_factory, tmp_path,
                                           monkeypatch) -> None:
    root = checkout_factory()
    monkeypatch.setenv(floor.REPOS_ENV, str(root))
    _b2input(root).write_text(
        "<modules>\n<module name=\"b2mn.dat\">\n<swtch>\n<name>a</name>\n"
        "</swtch>\n</module>\n</modules>\n", encoding="utf-8")
    with pytest.raises(build_switchsets.InventoryMissing) as got:
        build_switchsets.ensure_inventory(tmp_path / "inv")
    assert "holds no switch in its module named b2mn.dat" in got.value.reason


def test_a_documentation_that_moved_is_named_with_the_remedy(
        checkout_factory, tmp_path, monkeypatch) -> None:
    root = checkout_factory()
    monkeypatch.setenv(floor.REPOS_ENV, str(root))
    _b2input(root).unlink()
    with pytest.raises(build_switchsets.InventoryMissing) as got:
        build_switchsets.ensure_inventory(tmp_path / "inv")
    assert got.value.reason == f"{switch_inventory.B2INPUT} is not in this checkout"
    assert got.value.remedy == ("if B2.5 moved its switch documentation, a "
                                "newer version of solps-reader may know where")


def test_a_submodule_never_initialized_keeps_its_remedy(
        checkout_factory, tmp_path, monkeypatch) -> None:
    root = checkout_factory(uninitialized=frozenset({"modules/B2.5"}))
    monkeypatch.setenv(floor.REPOS_ENV, str(root))
    with pytest.raises(build_switchsets.InventoryMissing) as got:
        build_switchsets.ensure_inventory(tmp_path / "inv")
    assert "looks uninitialized" in got.value.reason
    assert got.value.remedy == (f"run: git -C {root / 'SOLPS-ITER'} "
                                "submodule update --init modules/B2.5")


def test_two_other_files_say_none_of_what_this_reader_reads() -> None:
    assert b2_5_drift.in_kinds(["a.txt"]) == (
        "none of what this reader reads (1 other file)")
    assert b2_5_drift.in_kinds(["a.txt", "b.txt"]) == (
        "none of what this reader reads (2 other files)")


def test_relation_checks_behind_returncode_and_git_errors(
        tmp_path: Path, monkeypatch) -> None:
    calls = []

    def fake_git(*args, cwd):
        calls.append(args)
        if len(calls) == 1:
            return subprocess.CompletedProcess(["git", *args], 0, "1\n", "")
        return subprocess.CompletedProcess(["git", *args], 128, "", "bad obj")

    monkeypatch.setattr(b2_5_drift, "_git", fake_git)
    assert b2_5_drift.relation(tmp_path, "a" * 40, "b" * 40) is None

    monkeypatch.undo()

    def raise_oserror(*args, **kwargs):
        raise FileNotFoundError("no git")

    monkeypatch.setattr(subprocess, "run", raise_oserror)
    assert b2_5_drift.relation(tmp_path, "a" * 40, "b" * 40) is None
    assert b2_5_drift.changed_files(tmp_path, "a" * 40, "b" * 40) is None

    def raise_timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(["git"], 300)

    monkeypatch.setattr(subprocess, "run", raise_timeout)
    assert b2_5_drift.relation(tmp_path, "a" * 40, "b" * 40) is None


def test_readings_at_degrades_on_broken_reference_xml(tmp_path: Path) -> None:
    work = tmp_path / "work"
    _git("init", "-q", str(work))
    _git("checkout", "-q", "-b", "main", cwd=work)
    (work / _DOCS).mkdir(parents=True)
    (work / _XML).write_text("<modules><unclosed>", encoding="utf-8")
    _git("add", ".", cwd=work)
    _git("commit", "-q", "-m", "broken ref xml", cwd=work)
    bad_ref = _git("rev-parse", "HEAD", cwd=work)
    (work / _XML).write_text(_ONE, encoding="utf-8")
    _git("commit", "-q", "-am", "fixed xml", cwd=work)
    good_head = _git("rev-parse", "HEAD", cwd=work)
    remote = tmp_path / "remote.git"
    _git("clone", "-q", "--bare", str(work), str(remote))
    checkout = _clone(tmp_path, remote, good_head)

    assert b2_5_drift.readings_at(checkout, bad_ref) is None
    lines = b2_5_drift.notice(_tree(tmp_path, bad_ref), checkout)
    assert len(lines) == 3
    assert "what the reader reads: 1 switch, 1 with a documented default, 0 read sites" in lines[2]


def test_readings_at_caches_by_ref_and_schema(
        tmp_path: Path, monkeypatch) -> None:
    remote, c = _remote(tmp_path)
    checkout = _clone(tmp_path, remote, c["c2"])
    cache = tmp_path / "inv_cache"
    cache.mkdir()

    pin_calls = []
    real_pin = b2_5_drift.pinned_checkout.pinned_root

    def spy_pin(*args, **kwargs):
        pin_calls.append(args)
        return real_pin(*args, **kwargs)

    monkeypatch.setattr(b2_5_drift.pinned_checkout, "pinned_root", spy_pin)
    first = b2_5_drift.readings_at(checkout, c["c1"], cache_dir=cache)
    assert first == {"switches": 1, "documented": 1, "with_reads": 0,
                     "read_sites": 0, "prohibited": 0}
    assert len(pin_calls) == 1

    # Second call reuses cache without pinning again
    second = b2_5_drift.readings_at(checkout, c["c1"], cache_dir=cache)
    assert second == first
    assert len(pin_calls) == 1

    # Schema bump invalidates the cache
    monkeypatch.setattr(switch_inventory, "SCHEMA", "askthedocs-switches/99")
    third = b2_5_drift.readings_at(checkout, c["c1"], cache_dir=cache)
    assert third == first
    assert len(pin_calls) == 2

    # Extraction version bump also invalidates the cache
    monkeypatch.setattr(switch_inventory, "EXTRACTION_VERSION", 99)
    fourth = b2_5_drift.readings_at(checkout, c["c1"], cache_dir=cache)
    assert fourth == first
    assert len(pin_calls) == 3


def test_renamed_name_tag_inside_switch_is_named(
        checkout_factory, tmp_path: Path, monkeypatch) -> None:
    root = checkout_factory()
    monkeypatch.setenv(floor.REPOS_ENV, str(root))
    _b2input(root).write_text(
        "<modules>\n<module name=\"b2mn.dat\">\n<switch>\n<key>a</key>\n"
        "<default>1.0</default>\n</switch>\n</module>\n</modules>\n",
        encoding="utf-8",
    )
    with pytest.raises(build_switchsets.InventoryMissing) as got:
        build_switchsets.ensure_inventory(tmp_path / "inv")
    assert "b2mn.dat" in got.value.reason
    assert "newer version of solps-reader" in got.value.remedy


def test_corrupt_cached_switches_json_rebuilds(
        checkout_factory, tmp_path: Path, monkeypatch) -> None:
    root = checkout_factory()
    monkeypatch.setenv(floor.REPOS_ENV, str(root))
    inv_dir = tmp_path / "inv"
    inv_path, _ = build_switchsets.ensure_inventory(inv_dir)
    # Corrupt switches.json while leaving switches-fingerprint.json intact
    inv_path.write_text("{corrupt json", encoding="utf-8")
    rebuilt_path, status = build_switchsets.ensure_inventory(inv_dir)
    assert "built from" in status
    parsed = json.loads(rebuilt_path.read_text(encoding="utf-8"))
    assert "counts" in parsed and "switches" in parsed


def test_xhtml_entities_utf8_error_names_entities_file(
        checkout_factory, tmp_path: Path, monkeypatch) -> None:
    root = checkout_factory()
    monkeypatch.setenv(floor.REPOS_ENV, str(root))
    ent = root / "SOLPS-ITER" / switch_inventory.ENTITIES
    ent.write_bytes(b"\xff\xfe bad utf-8")
    with pytest.raises(build_switchsets.InventoryMissing) as got:
        build_switchsets.ensure_inventory(tmp_path / "inv")
    assert switch_inventory.ENTITIES in got.value.reason
    assert switch_inventory.B2INPUT not in got.value.reason


def test_oserror_in_ensure_inventory_degrades_to_inventory_missing(
        checkout_factory, tmp_path: Path, monkeypatch) -> None:
    root = checkout_factory()
    monkeypatch.setenv(floor.REPOS_ENV, str(root))

    def boom(*args, **kwargs):
        raise PermissionError("permission denied")

    monkeypatch.setattr(switch_inventory, "inventory", boom)
    with pytest.raises(build_switchsets.InventoryMissing) as got:
        build_switchsets.ensure_inventory(tmp_path / "inv")
    assert "permission denied" in got.value.reason

