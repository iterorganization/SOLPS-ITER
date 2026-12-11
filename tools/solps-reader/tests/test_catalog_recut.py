"""The re-cut of the expected manifest: ``solps-reader catalog recut``
builds twice from nothing, requires the same list twice, writes the
list with its record, and reports what changed against the old list;
``--dry`` writes nothing; two differing builds are refused; a failed
build writes nothing.  One test runs the case gallery through the real
builders (two builds; the bundled synthetic fixtures, no example runs
needed).  The other tests stand a small fake in place of the builders
(a stand-in that writes an out tree of three files): the command's
logic reads the lists, never the pixels."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

from solps_reader import cli, expected_manifest, floor, recut

CATALOG = Path(__file__).resolve().parents[1] / "catalog"
sys.path.insert(0, str(CATALOG))


def _catalog_copy(tmp: Path) -> Path:
    dst = tmp / "pkg" / "catalog"
    shutil.copytree(
        CATALOG, dst,
        ignore=shutil.ignore_patterns("out", "__pycache__", "*.pyc",
                                      "expected-manifest*.json"))
    # the gallery's fixtures ship in tests/fixtures: the copied tree
    # needs them beside it
    shutil.copytree(CATALOG.parent / "tests" / "fixtures",
                    dst.parent / "tests" / "fixtures")
    return dst


@pytest.fixture
def scene(checkout_factory, tmp_path: Path, monkeypatch):
    """A private scene: a synthetic checkout as the root, a private
    HOME, and a copy of the catalog tree with the gallery's fixtures
    beside it.  Yields (tree, groups, sources): the groups are the
    gallery's two healthy ones, and the sources file records the
    gallery's cross-group pair."""
    monkeypatch.setenv(floor.REPOS_ENV, str(checkout_factory()))
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "nohome")
    monkeypatch.chdir(tmp_path)
    tree = _catalog_copy(tmp_path)
    fixtures = tree.parent / "tests" / "fixtures" / "gallery"
    groups = [fixtures / "alpha", fixtures / "beta"]
    sources = tmp_path / "gallery" / "sources.json"
    sources.parent.mkdir()
    sources.write_text(json.dumps(
        {"comparisons": [{"a": "alpha/FAM_X/run_a",
                          "b": "beta/FAM_X/run_c"}],
         "sources": []}), encoding="utf-8")
    return tree, groups, sources


def _flags(groups: list[Path]) -> list[str]:
    return [flag for g in groups for flag in ("--runs", str(g))]


def _stand_in_build(tree, out, group, sources):
    """The stand-in for the builders: it writes an out tree of three
    files that name the groups it was asked for (so two builds of the
    same groups give the same list, and other groups another)."""
    shutil.rmtree(out, ignore_errors=True)
    tags = sorted(Path(g).name for g in group if g != "--runs")
    (out / "site").mkdir(parents=True)
    runs = [{"name": f"{t}/FAM/run", "run_family": f"{t}/FAM",
             "group": t} for t in tags]
    (out / "index.json").write_text(json.dumps(
        {"runs": runs, "comparisons": [], "recorded_comparisons": []}),
        encoding="utf-8")
    (out / "site" / "index.html").write_text(
        "<p>" + " ".join(tags) + "</p>\n", encoding="utf-8")
    for t in tags:
        (out / f"{t}.txt").write_text(t, encoding="utf-8")
    return True, ""


def _stand_in(monkeypatch, build=None) -> None:
    monkeypatch.setattr(recut, "_build_once", build or _stand_in_build)


def test_the_recut_writes_a_list_equal_to_the_builds(scene) -> None:
    """The real path: the gallery's two groups through the four
    builders, twice."""
    tree, groups, sources = scene
    expected = tree / "expected-manifest.json"
    lines: list[str] = []
    rc = recut.recut(tree, expected, group=_flags(groups), sources=sources,
                     say=lines.append)
    assert rc == 0, "\n".join(lines)
    new = expected_manifest.load(expected)
    assert new["schema"] == expected_manifest.SCHEMA
    # the written list is the list of the build that stands, record
    # included (the toy B2.5 leg is no git repository: no commit)
    assert expected.read_text(encoding="utf-8") == (
        expected_manifest.text(tree / "out", None) + "\n")
    assert new["cut_from"] == {
        "b2_5_commit": None,
        "example_release": {"zenodo_record": None, "family_archives": {}},
        "matplotlib": expected_manifest.matplotlib_version()}
    assert new["counts"]["runs"] == 3 and new["counts"]["recorded_pairs"] == 1
    assert sum(1 for line in lines if line.startswith("build ")) == 2
    assert any(line.startswith("no committed list stood") for line in lines)
    assert any(line.startswith("written:") for line in lines)
    assert any("commit it" in line for line in lines)


def test_an_unchanged_input_leaves_nothing_to_cut(scene, monkeypatch) -> None:
    tree, groups, sources = scene
    expected = tree / "expected-manifest.json"
    _stand_in(monkeypatch)
    quiet: list[str] = []
    assert recut.recut(tree, expected, group=_flags(groups), sources=sources,
                       say=quiet.append) == 0
    before = expected.read_text(encoding="utf-8")
    lines: list[str] = []
    assert recut.recut(tree, expected, group=_flags(groups), sources=sources,
                       say=lines.append) == 0
    assert any("the same bytes, nothing to cut" in line for line in lines), \
        lines
    assert "nothing to write" in lines
    assert expected.read_text(encoding="utf-8") == before


def test_a_changed_input_is_reported(scene, monkeypatch) -> None:
    tree, groups, sources = scene
    expected = tree / "expected-manifest.json"
    _stand_in(monkeypatch)
    quiet: list[str] = []
    assert recut.recut(tree, expected, group=_flags(groups[:1]),
                       sources=sources, say=quiet.append) == 0
    lines: list[str] = []
    assert recut.recut(tree, expected, group=_flags(groups), sources=sources,
                       say=lines.append) == 0
    report = [line for line in lines
              if line.startswith("against the committed list ")]
    assert len(report) == 1, "\n".join(lines)
    # the second group's file is new, the index and the page grew:
    # nothing vanished, nothing was hashed otherwise at the same size
    assert ("0 files of another hash, 2 of another size, 0 gone, 1 new"
            in report[0]), report[0]
    named = [line.strip() for line in lines if line.startswith("  ")]
    assert named == ["index.json", "site/index.html", "beta.txt"], lines
    assert "; the counts moved" in report[0], report[0]
    assert expected_manifest.load(expected)["counts"]["runs"] == 2
    assert "written: " in "\n".join(lines)


def test_dry_shows_the_verdict_and_writes_nothing(scene, monkeypatch) -> None:
    tree, groups, sources = scene
    expected = tree / "expected-manifest.json"
    _stand_in(monkeypatch)
    lines: list[str] = []
    assert recut.recut(tree, expected, group=_flags(groups), sources=sources,
                       dry=True, say=lines.append) == 0
    assert not expected.exists()
    assert lines[-1] == ("--dry: the committed list was not written (the "
                         "two builds stand in the catalog tree's out/)")
    assert any(line.startswith("no committed list stood") for line in lines)
    assert not any(line.startswith("written:") for line in lines)
    # --dry against a list that would change: the change is reported,
    # and still nothing is written
    quiet: list[str] = []
    assert recut.recut(tree, expected, group=_flags(groups[:1]),
                       sources=sources, say=quiet.append) == 0
    before = expected.read_bytes()
    lines = []
    assert recut.recut(tree, expected, group=_flags(groups), sources=sources,
                       dry=True, say=lines.append) == 0
    assert any(line.startswith("against the committed list ") for line
               in lines), lines
    assert expected.read_bytes() == before


def test_two_differing_builds_are_refused(scene, monkeypatch) -> None:
    tree, groups, sources = scene
    expected = tree / "expected-manifest.json"
    # the stand-in answers another group the second time: the two
    # lists differ
    calls: list[int] = []

    def flaky(tree_, out, group, sources_):
        calls.append(1)
        return _stand_in_build(tree_, out,
                               group[:2] if len(calls) > 1 else group,
                               sources_)

    _stand_in(monkeypatch, flaky)
    lines: list[str] = []
    assert recut.recut(tree, expected, group=_flags(groups), sources=sources,
                       say=lines.append) == 2
    assert not expected.exists()
    assert any("FAIL: the two builds differ; the committed list was not "
               "written" in line for line in lines), lines
    # the first lines of the difference are shown
    assert any(line.startswith("  -") or line.startswith("  +")
               for line in lines), lines


def test_a_failed_build_writes_nothing(scene, monkeypatch) -> None:
    tree, groups, sources = scene
    expected = tree / "expected-manifest.json"
    _stand_in(monkeypatch, lambda tree, out, group, sources: (
        False, "FAIL: the build stopped at x (exit 1):\n  the last line"))
    lines: list[str] = []
    assert recut.recut(tree, expected, group=_flags(groups), sources=sources,
                       say=lines.append) == 2
    assert not expected.exists()
    assert lines == ["FAIL: the build stopped at x (exit 1):\n  the last line"]


def test_the_command_writes_the_list_of_its_running_matplotlib(
        scene, monkeypatch) -> None:
    tree, groups, sources = scene
    _stand_in(monkeypatch)
    version = expected_manifest.matplotlib_version()
    first = tree / "expected-manifest.json"
    # no list stands: the first list's name
    lines: list[str] = []
    assert recut.recut(tree, None, group=_flags(groups), sources=sources,
                       say=lines.append) == 0
    assert lines[3] == ("no committed list stood at expected-manifest.json: "
                        "this is the first cut")
    assert expected_manifest.load(first)["cut_from"]["matplotlib"] == version
    # the list names this Python's matplotlib: nothing to cut
    lines = []
    assert recut.recut(tree, None, group=_flags(groups), sources=sources,
                       say=lines.append) == 0
    assert lines[3] == (f"against the committed list expected-manifest.json "
                        f"(matplotlib {version}): the same bytes, nothing to cut")
    # a first list cut before the version was recorded: the re-cut makes
    # it this version's, and says what it was
    unversioned = expected_manifest.load(first)
    del unversioned["cut_from"]["matplotlib"]
    first.write_text(json.dumps(unversioned, indent=1, sort_keys=True) + "\n",
                     encoding="utf-8")
    lines = []
    assert recut.recut(tree, None, group=_flags(groups), sources=sources,
                       say=lines.append) == 0
    assert lines[3] == ("against the committed list expected-manifest.json "
                        "(a list cut before the matplotlib was recorded): "
                        "0 files of another hash, 0 of another size, 0 gone, "
                        "0 new; the record moved")
    assert expected_manifest.load(first)["cut_from"]["matplotlib"] == version
    # a first list of ANOTHER matplotlib: a new list of the tree
    other = json.loads(first.read_text(encoding="utf-8"))
    other["cut_from"]["matplotlib"] = "0.0.1"
    first.write_text(json.dumps(other, indent=1, sort_keys=True) + "\n",
                     encoding="utf-8")
    lines = []
    assert recut.recut(tree, None, group=_flags(groups), sources=sources,
                       say=lines.append) == 0
    new = tree / f"expected-manifest-matplotlib-{version}.json"
    assert lines[3] == f"no committed list stood at {new.name}: this is the first cut"
    assert new.is_file() and expected_manifest.load(new)["cut_from"]["matplotlib"] == version
    assert expected_manifest.load(first)["cut_from"]["matplotlib"] == "0.0.1"


def test_the_command_line_knows_the_verb() -> None:
    args = cli.build_parser().parse_args(["catalog", "recut", "--dry"])
    assert args.family == "catalog" and args.command == "recut"
    assert args.dry is True and args.catalog is None
    bare = cli.build_parser().parse_args(["catalog", "recut"])
    assert bare.dry is False
