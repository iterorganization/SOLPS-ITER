"""The remembered catalog sources: the share file, the add/remove/
list verbs, their refusals, and the folder pip installed the package
from (one place setup looks for the builders).

Everything synthetic and standalone: a temporary home (the share
lives under it), runs folders written as bare marker directories,
and the CLI driven through ``cli.main`` with the floor unset — the
group verbs are ungated by design (remembering a folder is not
analysis).
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from solps_reader import catalog_sources as src
from solps_reader import cli


# ---------------------------------------------------------------- fixtures

def _home(tmp: Path) -> Path:
    home = tmp / "home"
    home.mkdir()
    return home


def _runs_folder(tmp: Path, name: str, *, with_runs: bool = True) -> Path:
    """A runs root: a directory whose subdirectories are run
    families. One marker file makes a member a run."""
    root = tmp / name
    family = root / "FAM1"
    family.mkdir(parents=True)
    if with_runs:
        (family / "run1" / "b2fstate").parent.mkdir()
        (family / "run1" / "b2fstate").write_text("", encoding="ascii")
    return root


# ------------------------------------------------------------ the module

def test_sources_path_lives_in_the_share(tmp_path: Path) -> None:
    assert src.sources_path(tmp_path) == (
        tmp_path / ".local" / "share" / "solps_reader" / "catalog"
        / "sources.json")


def test_add_stores_absolute_path_and_default_label(
        tmp_path: Path) -> None:
    path = src.sources_path(_home(tmp_path))
    folder = _runs_folder(tmp_path, "archive")
    entry = src.add(path, str(folder / "."))  # a trailing-dot path
    assert entry["path"] == str(folder.resolve())
    assert entry["label"] == "archive"
    data = src.load(path)
    assert [e["label"] for e in data["sources"]] == ["archive"]


def test_add_label_overrides_and_slugs(tmp_path: Path) -> None:
    path = src.sources_path(_home(tmp_path))
    folder = _runs_folder(tmp_path, "My 2024 Archive!")
    entry = src.add(path, str(folder), label="Archive 2024")
    assert entry["label"] == "Archive 2024"
    assert src.slugify(entry["label"]) == "archive-2024"


def test_add_before_inserts_mid_list(tmp_path: Path) -> None:
    path = src.sources_path(_home(tmp_path))
    src.add(path, str(_runs_folder(tmp_path, "alpha")))
    src.add(path, str(_runs_folder(tmp_path, "beta")))
    src.add(path, str(_runs_folder(tmp_path, "gamma")), before="beta")
    labels = [e["label"] for e in src.load(path)["sources"]]
    assert labels == ["alpha", "gamma", "beta"]


def test_add_refuses_a_missing_folder(tmp_path: Path) -> None:
    path = src.sources_path(_home(tmp_path))
    with pytest.raises(src.SourcesError) as ei:
        src.add(path, str(tmp_path / "nope"))
    assert "not a directory" in str(ei.value)
    assert "catalog add" in str(ei.value)


def test_add_refuses_a_reserved_slug(tmp_path: Path) -> None:
    path = src.sources_path(_home(tmp_path))
    folder = _runs_folder(tmp_path, "switches")
    with pytest.raises(src.SourcesError) as ei:
        src.add(path, str(folder))
    assert "the site already uses" in str(ei.value)
    assert "--label" in str(ei.value)


def test_add_refuses_a_duplicate_slug(tmp_path: Path) -> None:
    path = src.sources_path(_home(tmp_path))
    src.add(path, str(_runs_folder(tmp_path, "runs")))
    with pytest.raises(src.SourcesError) as ei:
        src.add(path, str(_runs_folder(tmp_path / "elsewhere", "runs")))
    assert "already held by" in str(ei.value)


def test_add_refuses_a_label_without_address_characters(
        tmp_path: Path) -> None:
    path = src.sources_path(_home(tmp_path))
    folder = _runs_folder(tmp_path, "arch")
    with pytest.raises(src.SourcesError) as ei:
        src.add(path, str(folder), label="***")
    assert "no address characters" in str(ei.value)


def test_remove_by_label_and_by_path(tmp_path: Path) -> None:
    path = src.sources_path(_home(tmp_path))
    a = src.add(path, str(_runs_folder(tmp_path, "alpha")))
    src.add(path, str(_runs_folder(tmp_path, "beta")))
    entry = src.remove(path, "alpha")
    assert entry["path"] == a["path"]
    assert [e["label"] for e in src.load(path)["sources"]] == ["beta"]
    with pytest.raises(src.SourcesError):
        src.remove(path, a["path"])  # gone by label: by path refuses


def test_remove_refuses_unknown_and_names_the_groups(
        tmp_path: Path) -> None:
    path = src.sources_path(_home(tmp_path))
    src.add(path, str(_runs_folder(tmp_path, "alpha")))
    with pytest.raises(src.SourcesError) as ei:
        src.remove(path, "nope")
    assert "no group matches" in str(ei.value)
    assert "alpha" in str(ei.value)


def test_load_missing_is_the_empty_state(tmp_path: Path) -> None:
    data = src.load(src.sources_path(_home(tmp_path)))
    assert data == {"sources": [], "comparisons": []}


def test_save_load_roundtrip_preserves_comparisons(
        tmp_path: Path) -> None:
    path = src.sources_path(_home(tmp_path))
    src.add(path, str(_runs_folder(tmp_path, "alpha")))
    data = src.load(path)
    data["comparisons"].append({"a": "alpha/FAM1/run1",
                                "b": "beta/FAM1/run1"})
    src.save(path, data)
    assert src.load(path)["comparisons"] == [
        {"a": "alpha/FAM1/run1", "b": "beta/FAM1/run1"}]


def test_has_runs_answers_the_marker_probe(tmp_path: Path) -> None:
    assert src.has_runs(_runs_folder(tmp_path, "full"))
    assert not src.has_runs(_runs_folder(tmp_path, "empty",
                                         with_runs=False))


def test_a_corrupt_file_refuses_with_the_remedy(
        tmp_path: Path) -> None:
    path = src.sources_path(_home(tmp_path))
    path.parent.mkdir(parents=True)
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(src.SourcesError) as ei:
        src.load(path)
    assert "re-add your folders" in str(ei.value)


# --------------------------------------------------------------- the verbs

def _floorless(monkeypatch, tmp_path: Path) -> Path:
    """No REPOS_ENV, a temporary home, a temporary cwd: the group
    verbs must work with no checkout anywhere in sight."""
    monkeypatch.delenv("SOLPS_REPOS_ROOT", raising=False)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    (tmp_path / "home").mkdir(exist_ok=True)
    monkeypatch.chdir(tmp_path)
    return src.sources_path()


def test_cli_add_list_remove_roundtrip(
        monkeypatch, tmp_path: Path, capfd) -> None:
    path = _floorless(monkeypatch, tmp_path)
    folder = _runs_folder(tmp_path, "archive")
    assert cli.main(["catalog", "add", str(folder)]) == 0
    out = capfd.readouterr().out
    assert "archive  [ok]" in out
    assert "next: solps-reader catalog build" in out

    folder2 = _runs_folder(tmp_path, "current")
    assert cli.main(["catalog", "add", str(folder2)]) == 0
    capfd.readouterr()
    assert cli.main(["catalog", "list"]) == 0
    out = capfd.readouterr().out
    assert out.index("archive") < out.index("current")
    assert "example runs always follow last" in out

    assert cli.main(["catalog", "remove", "archive"]) == 0
    out = capfd.readouterr().out
    assert "removed archive" in out
    data = json.loads(path.read_text(encoding="utf-8"))
    assert [e["label"] for e in data["sources"]] == ["current"]


def test_cli_list_names_an_absent_folder(
        monkeypatch, tmp_path: Path, capfd) -> None:
    _floorless(monkeypatch, tmp_path)
    folder = _runs_folder(tmp_path, "gone")
    assert cli.main(["catalog", "add", str(folder)]) == 0
    capfd.readouterr()
    import shutil
    shutil.rmtree(folder)
    assert cli.main(["catalog", "list"]) == 0
    assert "[absent]" in capfd.readouterr().out


def test_cli_add_refusal_is_exit_two_with_the_remedy(
        monkeypatch, tmp_path: Path, capfd) -> None:
    _floorless(monkeypatch, tmp_path)
    assert cli.main(["catalog", "add",
                     str(tmp_path / "nope")]) == 2
    err = capfd.readouterr().err
    assert "not a directory" in err


def test_cli_add_on_read_only_home_exits_two_without_traceback(
        monkeypatch, tmp_path: Path, capfd) -> None:
    import os
    _floorless(monkeypatch, tmp_path)
    ro = tmp_path / "ro-home"
    ro.mkdir()
    runs = _runs_folder(tmp_path, "study")
    if os.name != "nt" and not (hasattr(os, "geteuid") and os.geteuid() == 0):
        ro.chmod(0o555)
        try:
            rc = cli.main(["catalog", "add", "--home", str(ro), str(runs)])
            assert rc == 2
            err = capfd.readouterr().err
            assert str(ro) in err
            assert "Traceback" not in err
            assert list(ro.glob("*.tmp")) == []
        finally:
            ro.chmod(0o755)
    # Also check .tmp cleanup when replace raises OSError (e.g. disk full)
    cat = tmp_path / "full-home"
    cat.mkdir()
    sf = cat / "sources.json"
    real_replace = Path.replace

    def fail_replace(self, target):
        if self.name.endswith(".tmp"):
            raise OSError(28, "No space left on device")
        return real_replace(self, target)

    monkeypatch.setattr(Path, "replace", fail_replace)
    with pytest.raises(src.SourcesError, match=str(cat)):
        src.save(sf, {"sources": [], "comparisons": []})
    assert list(cat.glob("*.tmp")) == []


# ------------------------------------------------- the move verb

def _three_groups(tmp_path: Path) -> Path:
    path = src.sources_path(_home(tmp_path))
    for name in ("alpha", "beta", "gamma"):
        src.add(path, str(_runs_folder(tmp_path, name)))
    return path


def test_move_by_ordinal(tmp_path: Path) -> None:
    path = _three_groups(tmp_path)
    entry, at = src.move(path, "gamma", "1")
    assert (entry["label"], at) == ("gamma", 1)
    assert [e["label"] for e in src.load(path)["sources"]] == \
        ["gamma", "alpha", "beta"]


def test_move_clamps_out_of_range_positions(tmp_path: Path) -> None:
    path = _three_groups(tmp_path)
    _, at = src.move(path, "alpha", "99")
    assert at == 3
    _, at = src.move(path, "alpha", "0")
    assert at == 1
    assert [e["label"] for e in src.load(path)["sources"]] == \
        ["alpha", "beta", "gamma"]


def test_move_words_first_last_up_down(tmp_path: Path) -> None:
    path = _three_groups(tmp_path)
    _, at = src.move(path, "beta", "first")
    assert at == 1
    _, at = src.move(path, "beta", "down")
    assert at == 2
    _, at = src.move(path, "beta", "last")
    assert at == 3
    _, at = src.move(path, "beta", "up")
    assert at == 2
    assert [e["label"] for e in src.load(path)["sources"]] == \
        ["alpha", "beta", "gamma"]


def test_move_words_clamp_at_the_ends(tmp_path: Path) -> None:
    path = src.sources_path(_home(tmp_path))
    for name in ("A", "B", "C", "D"):
        src.add(path, str(_runs_folder(tmp_path, name)), label=name)
    _, at = src.move(path, "A", "up")
    assert at == 1
    assert [e["label"] for e in src.load(path)["sources"]] == [
        "A", "B", "C", "D"]
    _, at = src.move(path, "D", "down")
    assert at == 4
    assert [e["label"] for e in src.load(path)["sources"]] == [
        "A", "B", "C", "D"]


def test_move_holding_the_position_changes_nothing(
        tmp_path: Path) -> None:
    path = _three_groups(tmp_path)
    _, at = src.move(path, "beta", "2")
    assert at == 2
    assert [e["label"] for e in src.load(path)["sources"]] == \
        ["alpha", "beta", "gamma"]


def test_move_refuses_an_unknown_group(tmp_path: Path) -> None:
    path = _three_groups(tmp_path)
    with pytest.raises(src.SourcesError, match="no group matches"):
        src.move(path, "delta", "1")


def test_move_refuses_an_ambiguous_reference(
        tmp_path: Path) -> None:
    path = src.sources_path(_home(tmp_path))
    folder = _runs_folder(tmp_path, "shared")
    src.add(path, str(folder), label="one")
    src.add(path, str(folder), label="two")
    with pytest.raises(src.SourcesError, match="more than one group"):
        src.move(path, str(folder), "1")


def test_move_refuses_without_two_groups(tmp_path: Path) -> None:
    path = src.sources_path(_home(tmp_path))
    # empty list: the unknown-group refusal fires first (it names the
    # groups, which is the more honest answer for a phantom name)
    with pytest.raises(src.SourcesError, match="no group matches"):
        src.move(path, "alpha", "1")
    src.add(path, str(_runs_folder(tmp_path, "solo")))
    with pytest.raises(src.SourcesError, match="nothing to move"):
        src.move(path, "solo", "1")


def test_move_refuses_a_non_position(tmp_path: Path) -> None:
    path = _three_groups(tmp_path)
    with pytest.raises(src.SourcesError, match="not a position"):
        src.move(path, "alpha", "banana")


def test_cli_move_and_the_post_add_hint(
        monkeypatch, tmp_path: Path, capfd) -> None:
    _floorless(monkeypatch, tmp_path)
    folder = _runs_folder(tmp_path, "archive")
    assert cli.main(["catalog", "add", str(folder)]) == 0
    out = capfd.readouterr().out
    assert "sits last in display order" in out
    assert "catalog move" in out

    folder2 = _runs_folder(tmp_path, "current")
    assert cli.main(["catalog", "add", str(folder2)]) == 0
    capfd.readouterr()
    assert cli.main(["catalog", "move", "current", "1"]) == 0
    out = capfd.readouterr().out
    assert "moved current to position 1 of 2" in out
    assert cli.main(["catalog", "list"]) == 0
    out = capfd.readouterr().out
    assert out.index("current") < out.index("archive")

    assert cli.main(["catalog", "move", "current", "up"]) == 0
    out = capfd.readouterr().out
    assert "moved current to position 1 of 2" in out
    assert cli.main(["catalog", "move", "nope", "1"]) == 2
    assert "no group matches" in capfd.readouterr().err


def test_cli_corrupt_file_refuses_cleanly_for_every_verb(
        monkeypatch, tmp_path: Path, capfd) -> None:
    """The manual pass's finding: `catalog list` let the corrupt-file
    refusal escape as a raw traceback with exit 1 — every group verb
    must answer it with the one-line remedy and exit 2."""
    _floorless(monkeypatch, tmp_path)
    path = src.sources_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("garbage", encoding="utf-8")
    for argv in (["catalog", "list"], ["catalog", "add", "/tmp"],
                 ["catalog", "move", "x", "1"], ["catalog", "remove", "x"]):
        assert cli.main(argv) == 2, argv
        captured = capfd.readouterr()
        assert "cannot read the sources file" in captured.err
        assert "re-add your folders" in captured.err
        assert "Traceback" not in captured.err + captured.out


# ------------------------------------------------- the catalog home redirect

def test_catalog_home_env_moves_the_root(
        monkeypatch, tmp_path: Path) -> None:
    """The one redirect: $SOLPS_READER_HOME moves the whole
    catalog root (the sources file derives from it); the default
    share stands when neither the env var nor the override is set."""
    scratch = tmp_path / "scratch-catalog"
    monkeypatch.setenv(src.CATALOG_HOME_ENV, str(scratch))
    assert src.catalog_root() == scratch
    assert src.sources_path() == scratch / "sources.json"
    # an explicit home argument still anchors the DEFAULT ladder
    assert src.sources_path(home=tmp_path / "h") == scratch / "sources.json"
    monkeypatch.delenv(src.CATALOG_HOME_ENV)
    assert src.catalog_root() == src.default_share_root()
    assert (src.sources_path(home=tmp_path / "h")
            == tmp_path / "h" / ".local" / "share" / "solps_reader"
            / "catalog" / "sources.json")


def test_catalog_root_override_beats_the_env(
        monkeypatch, tmp_path: Path) -> None:
    """Ladder order: the --home process override > the environment
    variable > the per-user share; clearing the override falls back
    through the env, not to the share."""
    monkeypatch.setenv(src.CATALOG_HOME_ENV, str(tmp_path / "envroot"))
    src.set_catalog_root(tmp_path / "flagged")
    try:
        assert src.catalog_root() == tmp_path / "flagged"
    finally:
        src.set_catalog_root(None)
    assert src.catalog_root() == tmp_path / "envroot"


def test_cli_home_flag_moves_the_remembered_catalog(
        monkeypatch, tmp_path: Path, capfd) -> None:
    """--home on a group verb: the sources file lands under the given
    root, not the per-user share (quota-limited home filesystems);
    and the later verbs read it back from there."""
    _floorless(monkeypatch, tmp_path)
    scratch = tmp_path / "scratch-catalog"
    folder = _runs_folder(tmp_path, "myruns")
    rc = cli.main(["catalog", "add", str(folder),
                   "--home", str(scratch)])
    out = capfd.readouterr().out
    assert rc == 0
    assert (scratch / "sources.json").is_file()
    assert not (tmp_path / "home" / ".local").exists()
    assert "scratch-catalog" in out
    # the follow-up verb needs no flag: the env-free default would
    # miss it, the env var finds it
    monkeypatch.setenv(src.CATALOG_HOME_ENV, str(scratch))
    assert cli.main(["catalog", "list"]) == 0
    assert "myruns" in capfd.readouterr().out


# ------------------------------------------ the folder pip installed from

def test_install_folder_is_what_pip_wrote_down(monkeypatch) -> None:
    """The folder pip installed the package from is read from the
    distribution's own record: a local folder (a plain install or an
    editable one) gives that folder; a wheel, a remote repository, a
    missing record, a damaged record, or a package that is not
    installed give None."""
    class _Distribution:
        def __init__(self, text):
            self.text = text

        def read_text(self, name):
            assert name == "direct_url.json"
            return self.text

    def pip_wrote(text_or_error):
        def distribution(name):
            assert name == "solps-reader"
            if isinstance(text_or_error, Exception):
                raise text_or_error
            return _Distribution(text_or_error)
        return distribution

    folder = "/opt/SOLPS-ITER/tools/solps-reader"
    plain = {"url": f"file://{folder}", "dir_info": {}}
    editable = {"url": f"file://{folder}", "dir_info": {"editable": True}}
    for record in (plain, editable):
        monkeypatch.setattr(src.metadata, "distribution",
                            pip_wrote(json.dumps(record)))
        assert src.install_folder() == Path(folder), record
    monkeypatch.setattr(src.metadata, "distribution", pip_wrote(
        json.dumps({"url": "file:///opt/my%20clone/tools/solps-reader",
                    "dir_info": {}})))
    assert src.install_folder() == Path("/opt/my clone/tools/solps-reader")
    for text in (None, "", "not json", json.dumps(["a", "list"]),
                 json.dumps({"url": "https://files.example.org/x-1.0.whl",
                             "archive_info": {"hashes": {}}}),
                 json.dumps({"url": "git+https://example.org/x.git",
                             "vcs_info": {}}),
                 json.dumps({"dir_info": {}}),
                 json.dumps({"url": "file://", "dir_info": {}})):
        monkeypatch.setattr(src.metadata, "distribution", pip_wrote(text))
        assert src.install_folder() is None, text
    monkeypatch.setattr(src.metadata, "distribution", pip_wrote(
        src.metadata.PackageNotFoundError("solps-reader")))
    assert src.install_folder() is None


def test_relative_home_and_env_resolve_against_caller_cwd(
        monkeypatch, tmp_path: Path, capfd) -> None:
    """Relative --home and SOLPS_READER_HOME (including '..' and nonexistent
    targets) resolve against the caller's cwd and hand an absolute
    SOLPS_READER_HOME to builder subprocesses; a symlinked default share is
    not reported as redirected."""
    _floorless(monkeypatch, tmp_path)
    work = tmp_path / "work" / "sub"
    work.mkdir(parents=True)
    monkeypatch.chdir(work)

    # 1. set_catalog_root with relative path (does not exist yet)
    src.set_catalog_root("./rel-cat")
    try:
        expected = (work / "rel-cat").resolve()
        assert src.catalog_root() == expected
        assert src.catalog_root().is_absolute()
        benv = src.builder_env()
        assert benv is not None and benv[src.CATALOG_HOME_ENV] == str(expected)
    finally:
        src.set_catalog_root(None)

    # 2. Relative path with '..'
    src.set_catalog_root("../sibling-cat")
    try:
        expected_sib = (work.parent / "sibling-cat").resolve()
        assert src.catalog_root() == expected_sib
        assert ".." not in src.catalog_root().parts
    finally:
        src.set_catalog_root(None)

    # 3. Relative SOLPS_READER_HOME with no --home: resolved and exported
    monkeypatch.setenv(src.CATALOG_HOME_ENV, "./env-cat")
    expected_env = (work / "env-cat").resolve()
    assert src.catalog_root() == expected_env
    assert src.redirected_root() == expected_env
    benv = src.builder_env()
    assert benv is not None and benv[src.CATALOG_HOME_ENV] == str(expected_env)
    monkeypatch.delenv(src.CATALOG_HOME_ENV)

    # 4. Symlinked default share is not reported as redirected catalog home
    real_home = tmp_path / "real_home"
    real_home.mkdir()
    sym_home = tmp_path / "sym_home"
    sym_home.symlink_to(real_home)
    monkeypatch.setenv("HOME", str(real_home))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: real_home))
    sym_default = sym_home / ".local" / "share" / "solps_reader" / "catalog"
    monkeypatch.setenv(src.CATALOG_HOME_ENV, str(sym_default))
    assert cli.main(["catalog", "list"]) == 0
    out = capfd.readouterr().out
    assert "catalog home:" not in out


def test_relative_env_home_build_includes_user_group_without_dirtying_catalog(
        checkout_factory, monkeypatch, tmp_path: Path) -> None:
    """A catalog build under a relative SOLPS_READER_HOME writes into the
    caller's folder, includes the added user group in the built site, and
    leaves the catalog tree clean."""
    import shutil
    cat_src = Path(__file__).resolve().parents[1] / "catalog"
    cat_copy = tmp_path / "catalog_tree"
    shutil.copytree(cat_src, cat_copy)
    before_entries = sorted(p.name for p in cat_copy.iterdir())

    root = checkout_factory()
    monkeypatch.setenv("SOLPS_REPOS_ROOT", str(root))
    home = tmp_path / "fake_home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    user_cwd = tmp_path / "user_cwd"
    user_cwd.mkdir()
    monkeypatch.chdir(user_cwd)
    monkeypatch.setenv(src.CATALOG_HOME_ENV, "./rel-env-home")

    grp = _runs_folder(tmp_path, "study")
    assert cli.main(["catalog", "add", str(grp), "--label", "mygrp"]) == 0
    assert (user_cwd / "rel-env-home" / "sources.json").is_file()

    rc = cli.main(["catalog", "build", "--no-examples",
                   "--catalog", str(cat_copy)])
    assert rc == 0
    site_index = user_cwd / "rel-env-home" / "out" / "site" / "index.html"
    assert site_index.is_file()
    assert "mygrp" in site_index.read_text(encoding="utf-8")
    assert sorted(p.name for p in cat_copy.iterdir()) == before_entries


def test_gallery_and_build_manifests_refuse_read_only_or_full_home_without_traceback(
        checkout_factory, monkeypatch, tmp_path: Path, capsys) -> None:
    """catalog gallery and build_manifests.run turn read-only (0555) and
    ENOSPC errors into one clean error line and exit 2 with no leftover
    temporary files."""
    import errno
    import importlib.util
    import os
    import sys

    root = checkout_factory()
    monkeypatch.setenv("SOLPS_REPOS_ROOT", str(root))
    cat_dir = Path(__file__).resolve().parents[1] / "catalog"
    if str(cat_dir) not in sys.path:
        sys.path.insert(0, str(cat_dir))
    spec = importlib.util.spec_from_file_location(
        "bm_ro_test", cat_dir / "build_manifests.py")
    assert spec and spec.loader
    bm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bm)

    grp = _runs_folder(tmp_path, "study")

    if os.name != "nt" and not (hasattr(os, "geteuid") and os.geteuid() == 0):
        ro = tmp_path / "ro_home"
        ro.mkdir()
        ro.chmod(0o555)
        try:
            rc_g = cli.main(["catalog", "gallery", "--home", str(ro),
                             "--catalog", str(cat_dir)])
            err_g = capsys.readouterr().err
            assert rc_g == 2
            assert "Traceback" not in err_g
            assert str(ro) in err_g

            rc_m = bm.run(["--no-examples", "--runs", str(grp),
                           "--out", str(ro / "out")])
            err_m = capsys.readouterr().err
            assert rc_m == 2
            assert "Traceback" not in err_m
            assert str(ro) in err_m
        finally:
            ro.chmod(0o755)
            src.set_catalog_root(None)

    # ENOSPC during gallery sources replace: clean exit 2, no .tmp left.
    full = tmp_path / "full_home"
    full.mkdir()
    real_replace = os.replace

    def fail_replace(a, b):
        if str(a).endswith(".tmp"):
            raise OSError(errno.ENOSPC, "No space left on device", str(b))
        return real_replace(a, b)

    monkeypatch.setattr(os, "replace", fail_replace)
    try:
        rc_full = cli.main(["catalog", "gallery", "--home", str(full),
                            "--catalog", str(cat_dir)])
        err_full = capsys.readouterr().err
        assert rc_full == 2
        assert "Traceback" not in err_full
        assert "No space left on device" in err_full
        gal = full / "gallery"
        assert list(gal.glob("*.tmp")) == []
    finally:
        src.set_catalog_root(None)


@pytest.mark.skipif(
    os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
    reason="POSIX non-root permissions required",
)
def test_catalog_home_under_locked_ancestor_refuses_in_one_line(
        monkeypatch, tmp_path: Path, capsys) -> None:
    """A catalog home under a folder at mode 000 (by --home or by
    $SOLPS_READER_HOME) answers one line naming that folder and exits 2
    on every Python: never a traceback (pathlib's probes raise before
    3.14), never an empty list read as "none remembered" (they answer
    False from 3.14 on)."""
    _floorless(monkeypatch, tmp_path)
    monkeypatch.delenv(src.CATALOG_HOME_ENV, raising=False)
    locked = tmp_path / "locked_parent"
    locked.mkdir()
    cat = locked / "cat"
    locked.chmod(0o000)
    try:
        rc = cli.main(["catalog", "list", "--home", str(cat)])
        shown = capsys.readouterr()
        assert rc == 2, shown.err
        assert "cannot enter" in shown.err and str(locked) in shown.err
        assert "permission denied" in shown.err
        assert "none remembered" not in shown.out

        rc = cli.main(["catalog", "open", "--home", str(cat)])
        err = capsys.readouterr().err
        assert rc == 2 and "cannot enter" in err and str(locked) in err
        assert "no built catalog site" not in err

        runs = _runs_folder(tmp_path, "study")
        rc = cli.main(["catalog", "add", str(runs), "--home", str(cat)])
        err = capsys.readouterr().err
        assert rc == 2 and "cannot enter" in err and str(locked) in err

        rc = cli.main(["catalog", "compare", "g/FAM1/run1", "g/FAM1/run1",
                       "--remove", "--home", str(cat)])
        err = capsys.readouterr().err
        assert rc == 2 and "cannot enter" in err and str(locked) in err

        monkeypatch.setenv(src.CATALOG_HOME_ENV, str(cat))
        rc = cli.main(["catalog", "list"])
        shown = capsys.readouterr()
        assert rc == 2 and "cannot enter" in shown.err
        assert "none remembered" not in shown.out
    finally:
        locked.chmod(0o755)
        src.set_catalog_root(None)


def test_catalog_home_absent_or_readable_answers_as_before(
        monkeypatch, tmp_path: Path, capsys) -> None:
    """The neighbours of the locked home: a home that does not exist
    yet is the empty state (not a refusal), a readable home lists its
    remembered group, and `catalog open` without a built site keeps
    its build remedy."""
    _floorless(monkeypatch, tmp_path)
    monkeypatch.delenv(src.CATALOG_HOME_ENV, raising=False)
    new_home = tmp_path / "not-yet"
    assert cli.main(["catalog", "list", "--home", str(new_home)]) == 0
    shown = capsys.readouterr()
    assert "none remembered" in shown.out and shown.err == ""

    runs = _runs_folder(tmp_path, "study")
    assert cli.main(["catalog", "add", str(runs), "--home", str(new_home),
                     "--label", "mine"]) == 0
    capsys.readouterr()
    assert cli.main(["catalog", "list", "--home", str(new_home)]) == 0
    shown = capsys.readouterr()
    assert "mine" in shown.out and "[ok]" in shown.out
    assert shown.err == ""

    assert cli.main(["catalog", "open", "--home", str(new_home)]) == 2
    assert "no built catalog site" in capsys.readouterr().err


@pytest.mark.skipif(
    os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
    reason="POSIX non-root permissions required",
)
def test_catalog_list_names_a_remembered_group_under_a_locked_ancestor(
        monkeypatch, tmp_path: Path, capsys) -> None:
    """A remembered group whose folder sits under a folder at mode 000:
    the list says so for that group and goes on.  Never a traceback
    (pathlib raises before Python 3.14), never "absent" (pathlib answers
    False from 3.14 on): the folder stands and cannot be entered."""
    _floorless(monkeypatch, tmp_path)
    monkeypatch.delenv(src.CATALOG_HOME_ENV, raising=False)
    home = tmp_path / "cat"
    locked = tmp_path / "locked_parent"
    runs = _runs_folder(locked, "runs")
    good = _runs_folder(tmp_path, "good")
    assert cli.main(["catalog", "add", str(runs), "--label", "mine",
                     "--home", str(home)]) == 0
    assert cli.main(["catalog", "add", str(good), "--label", "yours",
                     "--home", str(home)]) == 0
    capsys.readouterr()
    locked.chmod(0o000)
    try:
        rc = cli.main(["catalog", "list", "--home", str(home)])
        shown = capsys.readouterr()
        assert rc == 0, shown.err
        assert shown.err == "" and "Traceback" not in shown.out
        assert f"1. mine  [cannot enter]  {runs}" in shown.out, shown.out
        assert f"2. yours  [ok]  {good}" in shown.out, shown.out
    finally:
        locked.chmod(0o755)
        src.set_catalog_root(None)
    # the neighbours: a folder that is gone reads absent; a readable one keeps its status
    runs.rename(tmp_path / "moved-runs")
    assert cli.main(["catalog", "list", "--home", str(home)]) == 0
    out = capsys.readouterr().out
    assert f"1. mine  [absent]  {runs}" in out, out
    assert f"2. yours  [ok]  {good}" in out, out
