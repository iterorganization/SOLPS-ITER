"""The status verb rides the store discovery ladder.

Bare ``askthedocs status`` never falls back to the two-step
developer default (``out/`` beside the package), which inside an
installed package resolves into the venv and refuses a
perfectly good per-user index.  The verb must resolve exactly like
search and show: ``--db`` verbatim, then ``ASKTHEDOCS_DB``, then
the accepted placements, with the ladder's own loud refusal.
"""

from __future__ import annotations

import json
from pathlib import Path

from tests.conftest import make_store, needs_unreadable_files

from askthedocs.cli import build_parser, cmd_status
from askthedocs.locate import BUILD_SCHEMA, SUMMARY_NAME


def _make_valid_store(directory: Path) -> Path:
    """A valid index (database + manifest) inside *directory*."""
    db = make_store(directory)
    (directory / SUMMARY_NAME).write_text(
        json.dumps({"schema": BUILD_SCHEMA}), encoding="utf-8")
    return db


def _make_share_store(home: Path) -> Path:
    """A valid store in the per-user share under *home*."""
    return _make_valid_store(home / ".local" / "share" / "askthedocs")


def _isolate(monkeypatch, tmp_path: Path, home: Path) -> None:
    monkeypatch.chdir(tmp_path)  # no ./askthedocs-db beside the launch
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("ASKTHEDOCS_DB", raising=False)
    monkeypatch.delenv("SOLPS_REPOS_ROOT", raising=False)


def test_status_finds_the_user_share(tmp_path: Path, monkeypatch,
                                      capsys):
    home = tmp_path / "home"
    _make_share_store(home)
    _isolate(monkeypatch, tmp_path, home)
    rc = cmd_status(build_parser().parse_args(["status"]))
    out = capsys.readouterr().out
    assert rc == 0
    assert "index built from" in out


def test_status_refuses_loud_when_no_store_anywhere(tmp_path: Path,
                                                     monkeypatch,
                                                     capsys):
    _isolate(monkeypatch, tmp_path, tmp_path / "home")
    rc = cmd_status(build_parser().parse_args(["status"]))
    err = capsys.readouterr().err
    assert rc == 2
    assert "no askthedocs index on this machine" in err
    assert "Accepted placements" in err


def test_status_honors_explicit_db_verbatim(tmp_path: Path,
                                             monkeypatch, capsys):
    elsewhere = tmp_path / "elsewhere"
    db = make_store(elsewhere)
    (elsewhere / SUMMARY_NAME).write_text(
        json.dumps({"schema": BUILD_SCHEMA}), encoding="utf-8")
    _isolate(monkeypatch, tmp_path, tmp_path / "home")
    rc = cmd_status(build_parser().parse_args(
        ["status", "--db", str(db)]))
    out = capsys.readouterr().out
    assert rc == 0
    assert "index built from" in out


def test_status_follows_the_home_env(tmp_path: Path, monkeypatch,
                                      capsys):
    # $ASKTHEDOCS_HOME moves the share step: the index in the
    # redirected home answers, the (empty) per-user share never does
    scratch = tmp_path / "scratch" / "atd"
    _make_valid_store(scratch)
    _isolate(monkeypatch, tmp_path, tmp_path / "home")
    monkeypatch.setenv("ASKTHEDOCS_HOME", str(scratch))
    rc = cmd_status(build_parser().parse_args(["status"]))
    out = capsys.readouterr().out
    assert rc == 0
    assert "index built from" in out


def test_status_home_flag_beats_the_env(tmp_path: Path, monkeypatch,
                                        capsys):
    # --db beats --home beats $ASKTHEDOCS_HOME: the flag's home holds
    # the index, the variable points at an empty directory, and the
    # flag still wins (had it lost, discovery would refuse)
    from askthedocs.cli import main
    env_home = tmp_path / "env-home"          # empty on purpose
    flag_home = tmp_path / "flag-home"
    _make_valid_store(flag_home)
    _isolate(monkeypatch, tmp_path, tmp_path / "home")
    monkeypatch.setenv("ASKTHEDOCS_HOME", str(env_home))
    rc = main(["status", "--home", str(flag_home)])
    out = capsys.readouterr().out
    assert rc == 0
    assert "index built from" in out


# ------------------------------------------ a corpus that changes under a check

DOC = "SOLPS-ITER/doc/intro.rst"
CANNOT_READ = ("a corpus file cannot be read: {file} (Permission "
               "denied); freshness cannot be judged until the file is "
               "readable")


def test_status_reports_a_file_that_vanished_under_the_check(
        built, monkeypatch, capsys, vanish_before_hashing):
    # the diff lists it as removed, as the page does; exit 1 like any
    # drift, and no traceback
    from askthedocs import cli, floor
    _client, root, share = built
    monkeypatch.setenv(floor.REPOS_ENV, str(root))
    vanish_before_hashing(root / DOC)
    rc = cli.main(["status", "--db", str(share / "askthedocs.db")])
    shown = capsys.readouterr()
    assert rc == 1
    assert f"removed  corpus {DOC}" in shown.out
    assert "Traceback" not in shown.err


@needs_unreadable_files
def test_status_names_a_file_that_cannot_be_read(
        built, monkeypatch, capsys, make_unreadable):
    # the verdict cannot be made: the line names the file, exit 2
    # (nothing to compare), and no traceback
    from askthedocs import cli, floor
    _client, root, share = built
    monkeypatch.setenv(floor.REPOS_ENV, str(root))
    make_unreadable(root / DOC)
    rc = cli.main(["status", "--db", str(share / "askthedocs.db")])
    shown = capsys.readouterr()
    assert rc == 2
    assert shown.err.strip() == f"error: {CANNOT_READ.format(file=DOC)}"
    assert "Traceback" not in shown.err


def test_the_help_of_status_names_the_discovered_checkout_for_both_paths():
    # --iter and --gui resolve through the ladder like every gate (the
    # sibling layout is its last fallback): the help says so
    import io
    from contextlib import redirect_stdout
    parser = build_parser()
    status = next(action for action in parser._actions
                  if isinstance(getattr(action, "choices"), dict)
                  and "status" in action.choices).choices["status"]
    out = io.StringIO()
    with redirect_stdout(out):
        status.print_help()
    help_text = out.getvalue()
    assert help_text.count("(default: the discovered checkout)") == 2, help_text
    assert "sibling of this project" not in help_text


def test_incomplete_index_is_handled_across_cli_mcp_and_service(
        tmp_path, monkeypatch):
    # an index folder holding askthedocs.db without build_summary.json
    # raises StoreValidationError: every face answers cleanly without a
    # traceback, and the service routes answer 503
    import pytest
    from fastapi.testclient import TestClient
    from askthedocs import cli, locate, mcp, runtime, service, store

    share = tmp_path / "share"
    share.mkdir()
    conn = store.create(share / "askthedocs.db")
    conn.close()
    monkeypatch.setenv("ASKTHEDOCS_HOME", str(share))

    with pytest.raises(SystemExit) as excinfo:
        cli.main(["show", "abc123"])
    assert "build_summary.json" in str(excinfo.value)

    msg = mcp.get_chunk("abc123")
    assert msg.startswith("ERROR:")
    assert "build_summary.json" in msg

    ign = b"\x02" * 32
    app = service.create_app(ign=ign)
    assert app.state.db_path is None
    assert "build_summary.json" in (app.state.db_missing or "")

    client = TestClient(app, raise_server_exceptions=False)
    hdrs = {"X-Askthedocs-Ign": ign.hex()}
    r_search = client.get("/search", params={"q": "plasma"}, headers=hdrs)
    assert r_search.status_code == 503
    assert "build_summary.json" in r_search.json()["detail"]

    r_chunk = client.get("/chunk/abc123", headers=hdrs)
    assert r_chunk.status_code == 503
    assert "build_summary.json" in r_chunk.json()["detail"]

    # a failure inside create_app during service.main removes runtime.json
    # and closes the bound socket
    monkeypatch.setattr(
        service, "create_app",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    with pytest.raises(RuntimeError, match="boom"):
        service.main(["--port", "28956"])
    assert not runtime.record_path().exists()


def test_carried_rebuild_guards_same_file_switches_and_headless_manifest(
        tmp_path, monkeypatch):
    # build() handles same-path switches.json and manifest heads=None when
    # carrying B2.5 switches, and cmd_build prints carried switch summaries
    import json
    from askthedocs import build as build_mod, cli, state, store

    prev_dir = tmp_path / "prev"
    prev_dir.mkdir()
    prev_db = prev_dir / "askthedocs.db"
    prev_sw = prev_dir / "switches.json"
    prev_sw.write_text('{"switches": []}\n', encoding="utf-8")
    conn = store.create(prev_db)
    store.insert_chunks(conn, [
        store.Chunk(
            chunk_id="sw001", source="SOLPS-ITER/modules/B2.5/b2input.xml",
            cluster="source_switch", section="b2mndr_eirene", page=None,
            text="switch description",
        ),
    ])
    store.insert_manifest(conn, [
        (state.KIND_SWITCHES, "SOLPS-ITER", "modules/B2.5/b2input.xml", "aa"),
    ])
    conn.commit()
    conn.close()
    (prev_dir / "build_summary.json").write_text(json.dumps({
        "schema": build_mod.SCHEMA,
        "switches": {"json": "switches.json", "switches": 1, "read_sites": 0},
        "repo_heads": {"SOLPS-ITER/modules/B2.5": "abcdef123456"},
        "submodule_pointers": {},
        "sources": {"skipped": {}, "failed": []},
        "chunks": {"per_source": {}},
    }), encoding="utf-8")

    # headless manifest (heads=None) with absent B2.5 carrying from prev_db
    iter_dir = tmp_path / "SOLPS-ITER"
    (iter_dir / "modules" / "B2.5").mkdir(parents=True)
    (iter_dir / ".gitmodules").write_text(
        '[submodule "modules/B2.5"]\n\tpath = modules/B2.5\n',
        encoding="utf-8")
    manifest = {
        "files": [],
        "heads": None,
        "submodules": {"SOLPS-ITER": {"modules/B2.5": False}},
    }
    repos = {"SOLPS-ITER": iter_dir}
    out_db = tmp_path / "out.db"
    out_sum = tmp_path / "build_summary.json"
    # pass switches_path pointing to the exact same prev_sw file
    summary = build_mod.build(
        manifest, repos, out_db, out_sum,
        switches_path=prev_sw, include_fortran=False, carry_from=prev_db,
        submodule_states={"SOLPS-ITER": {"modules/B2.5": False}})
    assert summary["switches"]["carried"] is True
    assert summary["switches"]["chunks"] == 1
    assert summary["repo_heads"]["SOLPS-ITER/modules/B2.5"] == "abcdef123456"


def test_setup_ctrl_c_prints_one_line_and_exits_130(monkeypatch, capsys):
    """A KeyboardInterrupt during askthedocs setup prints one line and
    returns exit code 130 with no traceback."""
    from askthedocs import cli, setup as setup_mod

    def interrupted(*_a, **_k):
        raise KeyboardInterrupt()

    monkeypatch.setattr(setup_mod, "run_setup", interrupted)
    rc = cli.main(["setup"])
    err = capsys.readouterr().err
    assert rc == 130
    assert err.strip() == (
        "the index build was ended; the previous index stands unchanged")
    assert "Traceback" not in err
