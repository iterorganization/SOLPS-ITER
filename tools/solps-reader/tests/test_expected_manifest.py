"""The expected manifest of the example catalog: the list the catalog
check compares a build with, and its record of what the list was cut
from (the B2.5 commit of the checkout, the example release, the
matplotlib); a picture stands in the list by its pixels; the committed
list of a running matplotlib is the one whose record names it."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import pytest

from solps_reader import expected_manifest as em
from solps_reader import floor


def _git(cwd: Path, *cmd: str) -> None:
    subprocess.run(["git", "-C", str(cwd), *cmd], check=True,
                   capture_output=True)


def _build(out: Path, group: str = "example-runs",
           family: str = "FAM_A") -> None:
    """The two files a list is made of: an index with one run, and a
    page."""
    out.mkdir(parents=True, exist_ok=True)
    (out / "index.json").write_text(json.dumps(
        {"runs": [{"name": f"{group}/{family}/run_a",
                   "run_family": f"{group}/{family}", "group": group}],
         "comparisons": [], "recorded_comparisons": []}),
        encoding="utf-8")
    (out / "site").mkdir(exist_ok=True)
    (out / "site" / "index.html").write_text("<html></html>\n",
                                             encoding="utf-8")
    (out / ".DS_Store").write_bytes(b"finder")


def test_the_list_holds_every_file_with_its_size_and_hash(
        tmp_path: Path) -> None:
    out = tmp_path / "out"
    _build(out)
    files = em.file_list(out)
    assert [f[0] for f in files] == ["index.json", "site/index.html"]
    assert files[0][1] == (out / "index.json").stat().st_size
    assert len(files[0][2]) == 64 and files[1][1] == 14
    assert em.counts_of(out) == {"runs": 1, "deck_comparisons": 0,
                                 "recorded_pairs": 0, "switches_unknown": 0,
                                 "switches_commented_out": 0}
    listing = json.loads(em.text(out, None))
    assert listing["schema"] == em.SCHEMA
    assert [f[0] for f in listing["files"]] == ["index.json",
                                                "site/index.html"]


def test_the_counts_of_the_switch_sets_enter_the_list(tmp_path: Path) -> None:
    out = tmp_path / "out"
    _build(out)
    (out / "switchsets.json").write_text(json.dumps(
        {"counts": {"unknown_to_inventory": 2, "commented_out_switches": 2,
                    "runs": 1}}), encoding="utf-8")
    assert em.counts_of(out) == {"runs": 1, "deck_comparisons": 0,
                                 "recorded_pairs": 0, "switches_unknown": 2,
                                 "switches_commented_out": 2}
    listing = json.loads(em.text(out, None))
    assert listing["counts"]["switches_unknown"] == 2
    assert listing["counts"]["switches_commented_out"] == 2


def test_the_switch_counts_of_a_list_are_read_or_named_missing(
        tmp_path: Path) -> None:
    path = tmp_path / "expected-manifest.json"
    path.write_text(json.dumps(
        {"counts": {"runs": 9, "switches_unknown": 0,
                    "switches_commented_out": 2}}), encoding="utf-8")
    assert em.switch_counts(path) == {"switches_unknown": 0,
                                      "switches_commented_out": 2}
    # a list cut before the counts were recorded: the one remedy
    path.write_text(json.dumps({"counts": {"runs": 9}}), encoding="utf-8")
    with pytest.raises(ValueError) as got:
        em.switch_counts(path)
    assert "cut before the counts were recorded" in str(got.value)
    assert "solps-reader catalog recut" in str(got.value)


def test_the_record_names_the_b2_5_commit_and_the_example_release(
        checkout_factory, monkeypatch, tmp_path: Path) -> None:
    root = checkout_factory()
    monkeypatch.setenv(floor.REPOS_ENV, str(root))
    b25 = root / "SOLPS-ITER" / "modules" / "B2.5"
    _git(b25, "init", "-q")
    _git(b25, "config", "user.email", "t@example.invalid")
    _git(b25, "config", "user.name", "t")
    _git(b25, "add", "-A")
    _git(b25, "commit", "-qm", "the commit the build reads")
    head = subprocess.run(["git", "-C", str(b25), "rev-parse", "HEAD"],
                          capture_output=True, text=True).stdout.strip()
    out = tmp_path / "out"
    _build(out)
    examples = tmp_path / "examples"
    examples.mkdir()
    (examples / "Makefile").write_text(
        "EXTERNALDATA ?= https://zenodo.org/records/24390776\n",
        encoding="utf-8")
    (examples / "FAM_A.tar.gz.md5").write_text(
        "0123456789abcdef0123456789abcdef  FAM_A.tar.gz\n",
        encoding="utf-8")
    assert em.cut_from(out, examples) == {
        "b2_5_commit": head,
        "example_release": {
            "zenodo_record": "24390776",
            "family_archives": {"FAM_A": "0123456789abcdef0123456789abcdef"}},
        "matplotlib": em.matplotlib_version()}
    # a family without a checksum file is named with no md5
    _build(out, family="FAM_B")
    assert em.example_release(examples, ["FAM_A", "FAM_B"])["family_archives"] == {
        "FAM_A": "0123456789abcdef0123456789abcdef", "FAM_B": None}


def test_the_record_is_empty_where_nothing_stands(monkeypatch,
                                                  tmp_path: Path) -> None:
    # no rung of the floor's ladder answers (the ladder itself is pinned
    # by the gate tests: here its search simply ends without a checkout)
    def no_checkout(*args, **kwargs):
        raise floor.FloorError("error: no SOLPS-ITER checkout found")
    monkeypatch.setattr(floor, "discover", no_checkout)
    out = tmp_path / "out"
    _build(out)
    assert em.cut_from(out, None) == {
        "b2_5_commit": None,
        "example_release": {"zenodo_record": None, "family_archives": {}},
        "matplotlib": em.matplotlib_version()}


def test_a_record_in_words() -> None:
    full = {"b2_5_commit": "0123456789abcdef0123456789abcdef01234567",
            "example_release": {
                "zenodo_record": "24390776",
                "family_archives": {"FAM_A": "0123456789abcdef0123456789abcdef"}}}
    assert em.describe(full) == ("B2.5 01234567, the example release of "
                                 "Zenodo record 24390776, archives md5 "
                                 "FAM_A 0123456789ab")
    assert em.describe(None) == "no record (a list cut before records were kept)"
    assert em.describe({"b2_5_commit": None, "example_release": {}}) == (
        "B2.5 none, the example release (no Zenodo record named)")
    # the matplotlib the pictures were painted with closes the record
    assert em.describe(dict(full, matplotlib="3.11.2")).endswith(
        "FAM_A 0123456789ab, matplotlib 3.11.2")


def test_two_lists_are_compared_by_class(tmp_path: Path) -> None:
    old = {"counts": {"runs": 1}, "cut_from": {"b2_5_commit": "a"},
           "files": [["site/a", 3, "h1"], ["site/b", 3, "h1"],
                     ["site/c", 3, "h1"]]}
    new = {"counts": {"runs": 2}, "cut_from": {"b2_5_commit": "b"},
           "files": [["site/a", 3, "h2"], ["site/b", 4, "h1"],
                     ["site/d", 3, "h1"]]}
    assert em.changes(old, new) == {
        "rehashed": ["site/a"], "resized": ["site/b"],
        "gone": ["site/c"], "came": ["site/d"],
        "counts_moved": True, "record_moved": True}
    same = dict(new, files=list(new["files"]))
    assert em.changes(new, same) == {
        "rehashed": [], "resized": [], "gone": [], "came": [],
        "counts_moved": False, "record_moved": False}
    # no committed list yet: everything is new
    assert em.changes(None, new)["came"] == ["site/a", "site/b", "site/d"]


def _png(path: Path, pixels: list[list[int]], **save: object) -> None:
    from PIL import Image
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGBA", (len(pixels), 1))
    image = Image.frombytes("RGBA", (len(pixels), 1),
                            bytes(channel for pixel in pixels
                                  for channel in pixel))
    image.save(path, **save)


def test_a_picture_stands_in_the_list_by_its_pixels(tmp_path: Path) -> None:
    out = tmp_path / "out"
    _build(out)
    # the same pixels packed two ways: other bytes (a platform's zlib
    # decides them), one picture
    pixels = [[255, 0, 0, 255], [0, 255, 0, 128], [0, 0, 255, 255]]
    _png(out / "figures" / "a.png", pixels, compress_level=0)
    _png(out / "figures" / "b.png", pixels, compress_level=9)
    assert (out / "figures" / "a.png").stat().st_size != (
        out / "figures" / "b.png").stat().st_size
    files = {f[0]: f[1:] for f in em.file_list(out)}
    assert files["figures/a.png"] == files["figures/b.png"] == [
        12, hashlib.sha256(bytes(c for p in pixels for c in p)).hexdigest()]
    # a file of another kind is counted by its bytes
    assert files["site/index.html"][0] == 14
    assert files["site/index.html"][1] == hashlib.sha256(
        b"<html></html>\n").hexdigest()
    listing = json.loads(em.text(out, None))
    assert listing["schema"] == em.SCHEMA and "pixels" in listing["pictures"]


def test_the_committed_list_of_a_running_matplotlib_is_chosen_by_its_record(
        tmp_path: Path) -> None:
    tree = tmp_path / "catalog"
    tree.mkdir()
    first = {"schema": em.SCHEMA,
             "cut_from": {"b2_5_commit": "a", "example_release": {},
                          "matplotlib": "3.11.2"},
             "counts": {}, "files": []}
    second = {"schema": em.SCHEMA,
              "cut_from": {"b2_5_commit": "a", "example_release": {},
                           "matplotlib": "3.10.9"},
              "counts": {}, "files": []}
    (tree / em.LIST_NAME).write_text(json.dumps(first), encoding="utf-8")
    (tree / em.list_name("3.10.9")).write_text(
        json.dumps(second, indent=1), encoding="utf-8")
    assert em.lists(tree) == [(tree / "expected-manifest.json", "3.11.2"),
                              (tree / "expected-manifest-matplotlib-3.10.9.json",
                               "3.10.9")]
    assert em.list_for(tree, "3.11.2") == tree / "expected-manifest.json"
    assert em.list_for(tree, "3.10.9") == tree / "expected-manifest-matplotlib-3.10.9.json"
    assert em.list_for(tree, "3.11.3") is None
    assert em.choose(tree, "3.10.9") == tree / "expected-manifest-matplotlib-3.10.9.json"
    # a version no committed list names: the check's own message
    with pytest.raises(em.NoList) as refused:
        em.choose(tree, "3.11.3")
    message = str(refused.value)
    assert message.startswith("no committed expected manifest stands for "
                              "matplotlib 3.11.3: the committed lists name ")
    assert "expected-manifest.json (matplotlib 3.11.2)" in message
    assert "expected-manifest-matplotlib-3.10.9.json (matplotlib 3.10.9)" in message
    assert "solps-reader catalog recut" in message
    # a list cut before the version was recorded names none
    (tree / em.LIST_NAME).write_text(json.dumps({"schema": "catalog-expected-manifest/2",
                                                 "cut_from": {}, "counts": {},
                                                 "files": []}), encoding="utf-8")
    assert em.lists(tree)[0] == (tree / "expected-manifest.json", None)
    assert em.list_for(tree, "3.11.2") is None
    with pytest.raises(em.NoList) as refused:
        em.choose(tree, "3.11.2")
    assert "1 list(s) cut before the version was recorded" in str(refused.value)
    # an empty tree: nothing stands
    (tree / em.list_name("3.10.9")).unlink()
    (tree / em.LIST_NAME).unlink()
    assert em.lists(tree) == [] and em.list_for(tree, "3.11.2") is None
    with pytest.raises(em.NoList) as refused:
        em.choose(tree, "3.11.2")
    assert "the committed lists name none" in str(refused.value)


def test_the_list_a_recut_writes_for_a_matplotlib_version(
        tmp_path: Path) -> None:
    tree = tmp_path / "catalog"
    tree.mkdir()
    versioned = {"cut_from": {"matplotlib": "3.11.2"}}
    old = {"cut_from": {}}          # cut before the version was recorded
    # nothing stands: the first list's name
    assert em.target(tree, "3.11.2") == tree / "expected-manifest.json"
    # the first list cut before the version was recorded: the re-cut
    # makes it the running version's list (any version: it named none)
    (tree / em.LIST_NAME).write_text(json.dumps(old), encoding="utf-8")
    assert em.target(tree, "3.11.2") == tree / "expected-manifest.json"
    assert em.target(tree, "3.10.9") == tree / "expected-manifest.json"
    # the first list names a version: it is that version's, and another
    # version gets a new list of the tree
    (tree / em.LIST_NAME).write_text(json.dumps(versioned), encoding="utf-8")
    assert em.target(tree, "3.11.2") == tree / "expected-manifest.json"
    assert em.target(tree, "3.11.3") == tree / "expected-manifest-matplotlib-3.11.3.json"
    (tree / em.list_name("3.10.9")).write_text(
        json.dumps({"cut_from": {"matplotlib": "3.10.9"}}), encoding="utf-8")
    assert em.target(tree, "3.10.9") == tree / "expected-manifest-matplotlib-3.10.9.json"
    assert em.target(tree, "3.10.8") == tree / "expected-manifest-matplotlib-3.10.8.json"


def test_cut_from_honors_explicit_cwd_from_outside_checkout(
        checkout_factory, tmp_path: Path, monkeypatch) -> None:
    """expected_manifest.cut_from accepts cwd so check_catalog.sh and
    recut find the checkout even when launched from outside it."""
    root = checkout_factory()
    iter_path = root / "SOLPS-ITER"
    cat = iter_path / "tools" / "solps-reader" / "catalog"
    cat.mkdir(parents=True)
    out = tmp_path / "out"
    out.mkdir()
    (out / "index.json").write_text('{"runs": []}\n', encoding="utf-8")
    outside = tmp_path / "outside"
    outside.mkdir()
    monkeypatch.chdir(outside)
    monkeypatch.setattr(
        em, "b2_5_commit",
        lambda checkout: "deadbeef1234" if checkout == iter_path else None)
    assert em.cut_from(out, None)["b2_5_commit"] is None
    assert em.cut_from(out, None, cwd=cat)["b2_5_commit"] == "deadbeef1234"
