"""The SQLite binding seam: stdlib when its SQLite carries FTS5,
else the pip-provided pysqlite3 wheel, else the named-remedy
refusal.  The cluster shape this guards: a Python built against an
SQLite without the extension and a user with no administrator
rights (the field report; the wheel is an automatic dependency on
Linux x86_64 exactly for that case).
"""

from __future__ import annotations

import importlib
import sqlite3 as stdlib_sqlite3
import subprocess
import sys
import types
from pathlib import Path

import pytest

from askthedocs import _sqlite
from askthedocs import setup as atd_setup


def test_stdlib_wins_when_it_carries_fts5() -> None:
    """On a normal Python (FTS5 in the stdlib SQLite) the seam binds
    the stdlib module and the flag reads True: no fallback, no
    behavior change anywhere."""
    assert _sqlite.sqlite3 is stdlib_sqlite3
    assert _sqlite.has_fts5 is True


def _break_stdlib_fts5(monkeypatch) -> None:
    """Make the stdlib binding fail the FTS5 probe the way a cluster
    Python does: connect works, the FTS5 virtual-table creation
    raises.  The seam's own (reloaded, unpatched) probe then reads
    the stdlib as FTS5-less."""
    def broken_connect(*_a, **_k):
        class _Conn:
            def execute(self, sql):
                if "fts5" in sql:
                    raise stdlib_sqlite3.OperationalError(
                        "no such module: fts5")
                return None

            def close(self):
                pass
        return _Conn()

    monkeypatch.setattr(stdlib_sqlite3, "connect", broken_connect)


def _fake_pysqlite3() -> types.ModuleType:
    fake = types.ModuleType("pysqlite3")

    def connect(*_a, **_k):
        class _Conn:
            def execute(self, _sql):
                return None

            def close(self):
                pass
        return _Conn()

    fake.connect = connect
    return fake


def test_fallback_binds_pysqlite3_when_stdlib_lacks_fts5(
        monkeypatch) -> None:
    """The cluster shape: the stdlib probe fails, the pip-provided
    wheel is importable, and the seam binds IT (the binding decision
    happens at import time, so the test reloads the seam module over
    a poisoned stdlib)."""
    _break_stdlib_fts5(monkeypatch)
    fake = _fake_pysqlite3()
    monkeypatch.setitem(sys.modules, "pysqlite3", fake)
    try:
        mod = importlib.reload(_sqlite)
        assert mod.sqlite3 is fake
        assert mod.has_fts5 is True      # the wheel's probe passes
    finally:
        monkeypatch.undo()
        importlib.reload(_sqlite)        # restore the real binding
    assert _sqlite.sqlite3 is stdlib_sqlite3
    assert _sqlite.has_fts5 is True


def test_no_fts5_anywhere_stays_on_stdlib(monkeypatch) -> None:
    """Without the wheel the seam stays on the stdlib module (honest
    exception types) and the flag reads False; the refusals then
    carry the remedy."""
    _break_stdlib_fts5(monkeypatch)
    monkeypatch.setitem(sys.modules, "pysqlite3", None)  # ImportError
    try:
        mod = importlib.reload(_sqlite)
        assert mod.sqlite3 is stdlib_sqlite3
        assert mod.has_fts5 is False
    finally:
        monkeypatch.undo()
        importlib.reload(_sqlite)
    assert _sqlite.has_fts5 is True


def test_setup_refusal_names_each_platforms_remedy(
        monkeypatch, capsys) -> None:
    """The setup gate refuses before any work when no binding carries
    FTS5; the platform truth comes first: the wheel installs
    automatically on Linux x86_64 up to Python 3.14 (its wheels stop
    there), and the remedy everywhere else, 3.15 included, is a Python
    built with FTS5."""
    monkeypatch.setattr(_sqlite, "has_fts5", False)
    with pytest.raises(SystemExit) as ei:
        atd_setup._require_fts5()
    msg = str(ei.value)
    assert "lacks the FTS5" in msg
    assert "administrator" in msg
    assert ("on Linux x86_64, on Python 3.14 and older, the wheel "
            "pysqlite3-binary installs automatically with askthedocs") in msg
    assert "Elsewhere, and on Python 3.15 and newer, use a Python built with FTS5" in msg
    assert "standard python.org installers have it" in msg
    assert "Nothing was built" in msg
    assert msg.index("Linux x86_64") < msg.index("Elsewhere")


def test_open_readonly_uses_immutable_uri_and_handles_hash_and_space(
        store_factory, tmp_path: Path, monkeypatch) -> None:
    """All five read-only SQLite connection sites use URI-encoded
    mode=ro&immutable=1 so Lustre/NFSv3 nolock and #/space paths work."""
    import json
    from askthedocs import build as build_mod
    from askthedocs import locate, search, state, store

    special_dir = tmp_path / "dir #1 with spaces"
    db = store_factory(special_dir)
    summary_path = special_dir / locate.SUMMARY_NAME
    summary_path.write_text(
        json.dumps({"schema": locate.BUILD_SCHEMA}), encoding="utf-8"
    )

    uri = store.readonly_uri(db)
    assert "mode=ro" in uri and "immutable=1" in uri
    assert "%23" in uri and "%20" in uri

    seen_uris: list[str] = []
    real_connect = _sqlite.sqlite3.connect

    def spy_connect(target, *args, **kwargs):
        if kwargs.get("uri"):
            seen_uris.append(str(target))
        return real_connect(target, *args, **kwargs)

    monkeypatch.setattr(_sqlite.sqlite3, "connect", spy_connect)

    # 1. store.open_readonly + store.read_carry_chunks
    conn = store.open_readonly(db)
    assert store.count_chunks(conn) == 1
    conn.close()
    by_src, sw = store.read_carry_chunks(db, set())
    assert by_src == {} and sw == []

    # 2. search.connect
    sconn = search.connect(db)
    assert sconn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0] == 1
    sconn.close()

    # 3. locate.validate_store
    assert locate.validate_store(db) == "current"

    # 4. state.read_from_db
    rows = state.read_from_db(db)
    assert rows is not None and len(rows) == 1

    # 5. build.db_is_current
    build_mod.db_is_current(db, summary_path, {"files": [], "heads": {}})

    assert len(seen_uris) >= 6
    for u in seen_uris:
        assert "mode=ro" in u and "immutable=1" in u, u


def test_setup_and_reindexjob_build_sqlite_in_tmpdir_then_stage_and_swap(
        indexable_checkout, tmp_path: Path, monkeypatch) -> None:
    """SQLite builds inside local TMPDIR (never directly on $SCRATCH),
    validates, copies to unique staging files inside final_dir, and
    atomically swaps them via os.replace."""
    import os
    import tempfile
    from askthedocs import reindexjob, store

    local_tmp = tmp_path / "local-tmp"
    local_tmp.mkdir()
    final_dir = tmp_path / "scratch-final"
    monkeypatch.setenv("TMPDIR", str(local_tmp))
    monkeypatch.setattr(tempfile, "tempdir", None)

    created_dbs: list[Path] = []
    real_create = store.create

    def spy_create(path: Path):
        created_dbs.append(Path(path).resolve())
        return real_create(path)

    replaces: list[tuple[Path, Path]] = []
    real_replace = os.replace

    def spy_replace(src, dst):
        replaces.append((Path(src).resolve(), Path(dst).resolve()))
        return real_replace(src, dst)

    monkeypatch.setattr(store, "create", spy_create)
    monkeypatch.setattr(os, "replace", spy_replace)

    code = atd_setup.run_setup(
        indexable_checkout / "SOLPS-ITER", share=final_dir, install_icon=False
    )
    assert code == 0
    assert (final_dir / "askthedocs.db").is_file()
    assert created_dbs, "expected store.create to be called"
    assert local_tmp.resolve() in created_dbs[0].parents
    assert final_dir.resolve() not in created_dbs[0].parents
    db_swaps = [
        (src, dst) for src, dst in replaces
        if dst == (final_dir / "askthedocs.db").resolve()
    ]
    assert len(db_swaps) == 1
    assert db_swaps[0][0].parent == final_dir.resolve()
    assert list(local_tmp.iterdir()) == []
    assert not list(final_dir.glob("*.staging"))

    # reindexjob without --build-dir also builds in local TMPDIR
    final2 = tmp_path / "scratch-reindex"
    frame = tmp_path / "frame.json"
    result = tmp_path / "result.json"
    created_dbs.clear()
    rc = reindexjob.main([
        "--leg", f"SOLPS-ITER={indexable_checkout / 'SOLPS-ITER'}",
        "--leg", f"SOLPS-GUI={indexable_checkout / 'SOLPS-GUI'}",
        "--final-dir", str(final2),
        "--frame-file", str(frame),
        "--result-file", str(result),
    ])
    assert rc == 0
    assert (final2 / "askthedocs.db").is_file()
    assert created_dbs and local_tmp.resolve() in created_dbs[0].parents
    assert list(local_tmp.iterdir()) == []
    assert not list(final2.glob("*.staging"))



# ------------------------------------------ the end of a build
# A build that fails, is killed or runs out of room leaves nothing
# behind, says why in one line, and puts the old index back.  The
# harness is the swap alone: no enumeration, a fake build.

COMPANIONS = ("askthedocs.db", "build_summary.json", "switches.json",
              "corpus.json")


def _swap_harness(monkeypatch, tmp_path: Path):
    """The swap alone, on four OLD companions already served: returns
    the setup module, the index home and the four names.  The
    temporary build folder goes to a private TMPDIR (the sweep before
    a build would look at the real one)."""
    import tempfile
    from askthedocs import corpus, fortran, locate, switches
    from askthedocs import setup as setup_mod

    private_tmp = tmp_path / "local-tmp"
    private_tmp.mkdir()
    monkeypatch.setenv("TMPDIR", str(private_tmp))
    monkeypatch.setattr(tempfile, "tempdir", None)
    repo = tmp_path / "SOLPS-ITER"
    repo.mkdir()
    final = tmp_path / "final"
    final.mkdir()
    for name in COMPANIONS:
        (final / name).write_text("OLD " + name)

    def fake_build(manifest, repos, db_path, summary_path, *, switches_path,
                   **kw):
        for p in (db_path, summary_path, switches_path):
            p.write_text("NEW " + p.name)
        (db_path.parent / "corpus.json").write_text("NEW corpus.json")
        return {"chunks": {"total": 0, "per_cluster": {}, "per_source": {}},
                "sources": {"extracted": [], "failed": []},
                "db_sha256": "x"}

    monkeypatch.setattr(setup_mod.build_mod, "build", fake_build)
    monkeypatch.setattr(corpus, "walk_sources", lambda repos: iter(()))
    monkeypatch.setattr(fortran, "walk_paths", lambda root: iter(()))
    monkeypatch.setattr(switches, "census_reads", lambda root: {})
    monkeypatch.setattr(switches, "documented_defaults", lambda root: {})
    monkeypatch.setattr(corpus, "scan",
                        lambda *a, **k: {"files": [], "heads": {}})
    monkeypatch.setattr(locate, "validate_store", lambda p: "current")
    monkeypatch.setattr(locate, "record_home", lambda h: None)
    monkeypatch.setattr(locate, "clear_recorded_home", lambda: None)
    return setup_mod, final, repo, private_tmp


def _build(setup_mod, repo: Path, final: Path):
    from askthedocs.progress import Progress
    return setup_mod.run_index_build(
        {"SOLPS-ITER": repo}, bar=Progress(capture=True), final_dir=final)


def _hidden(final: Path) -> list[str]:
    return sorted(p.name for p in final.iterdir() if p.name.startswith("."))


def _old_stand(final: Path) -> bool:
    return all((final / n).read_text() == "OLD " + n for n in COMPANIONS)


def test_a_copy_that_fails_leaves_no_staging_file(tmp_path, monkeypatch):
    """The staging file is named before its copy starts: a copy that
    lands half a file and fails is removed with the ones before it."""
    import shutil
    setup_mod, final, repo, private_tmp = _swap_harness(monkeypatch, tmp_path)
    real_copy = shutil.copyfile

    def half_copy(src, dst, **kw):
        data = Path(src).read_bytes()
        if Path(dst).parent == final and str(dst).endswith(".staging") \
                and "build_summary" in str(dst):
            with open(dst, "wb") as handle:
                handle.write(data[: len(data) // 2])
                handle.flush()
                raise OSError(28, "No space left on device", str(dst))
        return real_copy(src, dst, **kw)

    monkeypatch.setattr(shutil, "copyfile", half_copy)
    with pytest.raises(Exception) as info:  # noqa: B017 - judged below
        _build(setup_mod, repo, final)
    assert _hidden(final) == []
    assert _old_stand(final)
    assert list(private_tmp.iterdir()) == []
    assert isinstance(info.value, RuntimeError), repr(info.value)
    assert "No space left on device" in str(info.value)


def test_a_refused_replace_puts_back_the_files_replaced_before_it(
        tmp_path, monkeypatch):
    """Four replaces in a loop are one act: when the third is refused,
    the two that ran are undone from the copies aside, nothing new
    stays, and the four old files are whole."""
    import os
    setup_mod, final, repo, private_tmp = _swap_harness(monkeypatch, tmp_path)
    real_replace = os.replace
    calls: list[str] = []

    def flaky_replace(src, dst):
        calls.append(Path(dst).name)
        if len(calls) == 3:  # a reader holds switches.json open
            raise OSError(13, "Permission denied", str(dst))
        return real_replace(src, dst)

    monkeypatch.setattr(os, "replace", flaky_replace)
    with pytest.raises(Exception) as info:  # noqa: B017 - judged below
        _build(setup_mod, repo, final)
    assert _old_stand(final), {n: (final / n).read_text()
                               for n in COMPANIONS}
    assert _hidden(final) == []
    assert list(private_tmp.iterdir()) == []
    assert isinstance(info.value, RuntimeError), repr(info.value)
    line = str(info.value)
    assert "Permission denied" in line and str(final) in line, line


def test_a_disk_that_fills_ends_in_one_sentence_with_the_place_and_reason(
        tmp_path, monkeypatch):
    """The build itself turns the system's error into one sentence
    (the reason, the place, what stands): the CLI and the service's
    job report the same words, never a traceback."""
    import shutil
    setup_mod, final, repo, private_tmp = _swap_harness(monkeypatch, tmp_path)
    real_copy = shutil.copyfile

    def disk_fills(src, dst, **kw):
        data = Path(src).read_bytes()
        if Path(dst).parent == final and str(dst).endswith(".staging"):
            with open(dst, "wb") as handle:
                handle.write(data[: len(data) // 2])
                handle.flush()
                raise OSError(28, "No space left on device", str(dst))
        return real_copy(src, dst, **kw)

    monkeypatch.setattr(shutil, "copyfile", disk_fills)
    with pytest.raises(RuntimeError) as info:
        _build(setup_mod, repo, final)
    line = str(info.value)
    assert "\n" not in line and line == line.strip(), line
    assert line.startswith("error: the index build stopped: "
                           "No space left on device"), line
    assert f"at {final}" in line, line
    assert line.endswith("the previous index stands unchanged"), line
    assert _hidden(final) == [] and _old_stand(final)
    assert list(private_tmp.iterdir()) == []


def test_setup_prints_one_sentence_for_an_error_of_the_system(
        indexable_checkout, tmp_path):
    """The setup verb ends in one line (exit code 1) when the system
    stops it: no room, or SQLite's own 'disk is full'.  The build is
    replaced by the error, so the verb alone is under test."""
    import os
    import subprocess
    home = tmp_path / "home"
    home.mkdir()
    env = dict(os.environ, HOME=str(home), PYTHONDONTWRITEBYTECODE="1")
    program = (
        "import sys\n"
        "from askthedocs import cli, setup\n"
        "from askthedocs._sqlite import sqlite3\n"
        "kind = sys.argv[1]\n"
        "def stopped(*a, **k):\n"
        "    if kind == 'room':\n"
        "        raise OSError(28, 'No space left on device', sys.argv[3])\n"
        "    raise sqlite3.OperationalError('database or disk is full')\n"
        "setup.run_index_build = stopped\n"
        "sys.exit(cli.main(['setup', sys.argv[2]]))\n")
    checkout = indexable_checkout / "SOLPS-ITER"
    staging = tmp_path / "share" / ".askthedocs.db.login01.4242.staging"
    for kind, reason, place in (
            ("room", "No space left on device", f"at {staging.parent}"),
            ("sqlite", "database or disk is full",
             f"while building in the temporary folder for the index "
             f"home {home / '.local' / 'share' / 'askthedocs'}")):
        proc = subprocess.run(
            [sys.executable, "-c", program, kind, str(checkout), str(staging)],
            capture_output=True, text=True, env=env, timeout=120)
        err = proc.stderr
        assert proc.returncode == 1, (kind, err)
        assert "Traceback" not in err, err
        lines = [ln for ln in err.splitlines() if ln.strip()]
        assert len(lines) == 1, (kind, err)
        assert lines[0] == ("error: the index build stopped: "
                            f"{reason} {place}; "
                            "the previous index stands unchanged"), lines[0]
    assert not staging.parent.exists() or not list(staging.parent.iterdir())


def test_a_sigterm_in_the_copy_window_leaves_nothing_behind(tmp_path):
    """SIGTERM takes the road of a Ctrl-C: the staging file and the
    temporary build folder are removed, the old index stands, and the
    process ends with one line (a slow copy holds it in the window)."""
    import os
    import signal
    import subprocess
    import time
    home = tmp_path / "home"
    home.mkdir()
    private_tmp = tmp_path / "local-tmp"
    private_tmp.mkdir()
    final = tmp_path / "final"
    final.mkdir()
    for name in COMPANIONS:
        (final / name).write_text("OLD " + name)
    script = tmp_path / "slowbuild.py"
    script.write_text(
        "import shutil, sys, time\n"
        "from pathlib import Path\n"
        "from askthedocs import corpus, fortran, locate, setup, switches\n"
        "from askthedocs.progress import Progress\n"
        "final = Path(sys.argv[1])\n"
        "def fake_build(manifest, repos, db_path, summary_path, *,\n"
        "               switches_path, **kw):\n"
        "    for p in (db_path, summary_path, switches_path):\n"
        "        p.write_text('NEW ' + p.name)\n"
        "    (db_path.parent / 'corpus.json').write_text('NEW corpus.json')\n"
        "    return {'chunks': {'total': 0, 'per_cluster': {},\n"
        "                       'per_source': {}},\n"
        "            'sources': {'extracted': [], 'failed': []}}\n"
        "setup.build_mod.build = fake_build\n"
        "corpus.walk_sources = lambda repos: iter(())\n"
        "fortran.walk_paths = lambda root: iter(())\n"
        "switches.census_reads = lambda root: {}\n"
        "switches.documented_defaults = lambda root: {}\n"
        "corpus.scan = lambda *a, **k: {'files': [], 'heads': {}}\n"
        "locate.validate_store = lambda p: 'current'\n"
        "locate.record_home = lambda h: None\n"
        "locate.clear_recorded_home = lambda: None\n"
        "real_copy = shutil.copyfile\n"
        "def slow_copy(src, dst, **kw):\n"
        "    real_copy(src, dst, **kw)\n"
        "    print('copied', flush=True)\n"
        "    time.sleep(30)\n"
        "shutil.copyfile = slow_copy\n"
        "repo = final.parent / 'SOLPS-ITER'\n"
        "repo.mkdir(exist_ok=True)\n"
        "setup.run_index_build({'SOLPS-ITER': repo},\n"
        "                      bar=Progress(capture=True), final_dir=final)\n",
        encoding="utf-8")
    env = dict(os.environ, HOME=str(home), TMPDIR=str(private_tmp),
               PYTHONDONTWRITEBYTECODE="1")
    proc = subprocess.Popen([sys.executable, str(script), str(final)],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, env=env)
    deadline = time.monotonic() + 90
    while not list(final.glob(".*.staging")) and proc.poll() is None \
            and time.monotonic() < deadline:
        time.sleep(0.05)
    staging = list(final.glob(".*.staging"))
    proc.send_signal(signal.SIGTERM)
    _out, err = proc.communicate(timeout=90)
    assert staging, "the child never reached the copy window: " + err
    assert _hidden(final) == [], "left beside the index: " + _hidden(final).__repr__()
    assert _old_stand(final)
    assert list(private_tmp.iterdir()) == []
    assert proc.returncode == 1, (proc.returncode, err)
    assert "Traceback" not in err, err
    assert [ln for ln in err.splitlines() if ln.strip()] == [
        "error: the index build was ended by signal 15 (SIGTERM); "
        "the previous index stands unchanged"], err


def test_the_sweep_before_a_build_removes_stale_leftovers_only(
        tmp_path, monkeypatch):
    """Earlier builds' leftovers go: a staging file or a copy aside
    whose process is gone, or older than a day (another host cannot
    be asked); a temporary build folder older than a day.  What is
    live, fresh from another host, or not a leftover stays."""
    import os
    import socket
    import time
    setup_mod, final, repo, private_tmp = _swap_harness(monkeypatch, tmp_path)
    host = socket.gethostname()
    gone = subprocess.Popen([sys.executable, "-c", "pass"])
    gone.wait()
    alive = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(120)"])
    try:
        two_days = time.time() - 2 * 86400

        def leftover(name: str, age: float | None = None) -> Path:
            path = final / name
            path.write_text("leftover")
            if age is not None:
                os.utime(path, (age, age))
            return path

        dead = leftover(f".askthedocs.db.{host}.{gone.pid}.staging")
        old_other_host = leftover(".corpus.json.login42.4242.staging", two_days)
        old_aside = leftover(f".switches.json.{host}.4242.aside", two_days)
        # another process of this host, alive: its name is not one this
        # build gives its own staging files (those carry this process)
        live = leftover(f".askthedocs.db.{host}.{alive.pid}.aside")
        fresh_other_host = leftover(".askthedocs.db.login42.4242.aside")
        not_a_leftover = leftover(".reindex-frame.json")
        old_tmp = private_tmp / "askthedocs-build-old"
        old_tmp.mkdir()
        os.utime(old_tmp, (two_days, two_days))
        new_tmp = private_tmp / "askthedocs-build-new"
        new_tmp.mkdir()

        _build(setup_mod, repo, final)

        assert not dead.exists() and not old_other_host.exists()
        assert not old_aside.exists()
        assert live.exists() and fresh_other_host.exists()
        assert not_a_leftover.exists()
        assert not old_tmp.exists()
        # the build's own temporary folder went; a fresh one is not touched
        assert sorted(p.name for p in private_tmp.iterdir()) == [new_tmp.name]
        assert all((final / n).read_text() == "NEW " + n for n in COMPANIONS)
        assert sorted(p.name for p in final.iterdir()
                      if p.name.startswith(".")) == [
            live.name, fresh_other_host.name, not_a_leftover.name]
    finally:
        alive.kill()
        alive.wait()


def test_the_sweep_handles_dotted_hostnames(tmp_path, monkeypatch):
    """Dotted hostnames (FQDNs and .local hosts) sweep dead local
    leftovers while leaving another host's fresh leftovers intact."""
    import socket
    setup_mod, final, _repo, _private_tmp = _swap_harness(
        monkeypatch, tmp_path)
    monkeypatch.setattr(socket, "gethostname", lambda: "login01.iter.org")
    gone = subprocess.Popen([sys.executable, "-c", "pass"])
    gone.wait()
    dead_staging = final / f".askthedocs.db.login01.iter.org.{gone.pid}.staging"
    dead_aside = final / f".switches.json.login01.iter.org.{gone.pid}.aside"
    other_host = final / ".askthedocs.db.login02.iter.org.4242.staging"
    for p in (dead_staging, dead_aside, other_host):
        p.write_text("leftover")

    setup_mod._sweep_stale(final)

    assert not dead_staging.exists()
    assert not dead_aside.exists()
    assert other_host.exists()


def test_a_copy_aside_failure_leaves_no_aside_and_prefers_hard_link(
        tmp_path, monkeypatch):
    """Copy-aside prefers os.link (zero extra bytes on the same
    filesystem) and registers the .aside path BEFORE copying on
    fallback, so ENOSPC mid-copy never leaks a partial .aside file."""
    import os
    import shutil
    setup_mod, final, repo, private_tmp = _swap_harness(monkeypatch, tmp_path)

    # Part 1: when hard-linking is refused, fallback copy registers keep
    # before writing so a mid-copy ENOSPC leaves no .aside behind.
    monkeypatch.setattr(os, "link", lambda s, d: (_ for _ in ()).throw(
        OSError(18, "Invalid cross-device link")))
    real_copy = shutil.copyfile

    def half_aside(src, dst, **kw):
        if Path(dst).parent == final and str(dst).endswith(".aside"):
            with open(dst, "wb") as handle:
                handle.write(b"partial")
                handle.flush()
                raise OSError(28, "No space left on device", str(dst))
        return real_copy(src, dst, **kw)

    monkeypatch.setattr(shutil, "copyfile", half_aside)
    with pytest.raises(RuntimeError) as info:
        _build(setup_mod, repo, final)
    assert "No space left on device" in str(info.value)
    assert _hidden(final) == [], _hidden(final)
    assert _old_stand(final)
    assert list(private_tmp.iterdir()) == []

    # Part 2: when hard-linking works, .aside shares dest's inode.
    monkeypatch.undo()
    hl = tmp_path / "hardlink"
    hl.mkdir()
    setup_mod, final2, repo2, _ = _swap_harness(monkeypatch, hl)
    old_inos = {n: (final2 / n).stat().st_ino for n in COMPANIONS}
    linked_inos: dict[str, int] = {}
    real_replace = os.replace

    def observe_replace(src, dst):
        if not linked_inos:
            for p in final2.glob(".*.aside"):
                for n in COMPANIONS:
                    if p.name.startswith(f".{n}."):
                        linked_inos[n] = p.stat().st_ino
        return real_replace(src, dst)

    monkeypatch.setattr(os, "replace", observe_replace)
    _build(setup_mod, repo2, final2)
    assert linked_inos == old_inos, (linked_inos, old_inos)


def test_a_refused_replace_on_a_first_build_leaves_nothing_behind(
        tmp_path, monkeypatch):
    """On a first build (empty final_dir, no aside backups), a replace
    that fails after earlier files landed removes the placed files too.
    Separately, an unused aside whose unlink fails never triggers
    'could not be undone' when its dest was never replaced."""
    import os
    setup_mod, final, repo, private_tmp = _swap_harness(monkeypatch, tmp_path)
    for n in COMPANIONS:
        (final / n).unlink()
    real_replace = os.replace
    calls: list[str] = []

    def fail_third(src, dst):
        calls.append(Path(dst).name)
        if len(calls) == 3:
            raise OSError(13, "Permission denied", str(dst))
        return real_replace(src, dst)

    monkeypatch.setattr(os, "replace", fail_third)
    with pytest.raises(RuntimeError) as info:
        _build(setup_mod, repo, final)
    assert "Permission denied" in str(info.value)
    assert list(final.iterdir()) == [], list(final.iterdir())
    assert list(private_tmp.iterdir()) == []

    # unused aside whose unlink fails must not raise 'could not be undone'
    monkeypatch.undo()
    sub = tmp_path / "unused_aside"
    sub.mkdir()
    stage = sub / ".askthedocs.db.h.1.staging"
    dest = sub / "askthedocs.db"
    keep = sub / ".askthedocs.db.h.1.aside"
    stage.write_text("NEW")
    dest.write_text("OLD")
    keep.write_text("OLD")
    real_unlink = Path.unlink

    def fail_keep_unlink(self, *a, **k):
        if self == keep:
            raise OSError(13, "Permission denied", str(self))
        return real_unlink(self, *a, **k)

    monkeypatch.setattr(Path, "unlink", fail_keep_unlink)
    setup_mod._undo_swap([(keep, dest, stage)], [(stage, dest)])
    assert dest.read_text() == "OLD"
    assert not stage.exists()


def test_the_sweep_leaves_other_users_tmp_build_folders_alone(
        tmp_path, monkeypatch):
    """Under a shared TMPDIR, _sweep_stale only removes askthedocs-build-*
    folders owned by the current user."""
    import os
    import time
    if not hasattr(os, "getuid"):
        pytest.skip("POSIX uid check only")
    setup_mod, final, _repo, private_tmp = _swap_harness(monkeypatch, tmp_path)
    two_days = time.time() - 2 * 86400
    foreign = private_tmp / "askthedocs-build-foreign"
    foreign.mkdir()
    os.utime(foreign, (two_days, two_days))
    mine = private_tmp / "askthedocs-build-mine"
    mine.mkdir()
    os.utime(mine, (two_days, two_days))

    real_stat = Path.stat
    my_uid = os.getuid()

    def fake_stat(self, *a, **k):
        st = real_stat(self, *a, **k)
        if self == foreign:
            # copy stat_result with a different st_uid (index 4)
            vals = list(st)
            vals[4] = my_uid + 1
            return os.stat_result(vals)
        return st

    monkeypatch.setattr(Path, "stat", fake_stat)
    setup_mod._sweep_stale(final)
    assert foreign.exists()
    assert not mine.exists()


def test_store_create_sets_exclusive_locking_and_memory_journal(tmp_path):
    """store.create uses EXCLUSIVE locking and MEMORY journal so index
    builds succeed on scratch filesystems without POSIX locks."""
    from askthedocs import store
    db = tmp_path / "build.db"
    conn = store.create(db)
    try:
        lm = conn.execute("PRAGMA locking_mode").fetchone()[0]
        jm = conn.execute("PRAGMA journal_mode").fetchone()[0]
        assert str(lm).lower() == "exclusive", lm
        assert str(jm).lower() == "memory", jm
    finally:
        conn.close()
    # read-only immutable open still reads the built store cleanly
    ro = store.open_readonly(db)
    try:
        assert ro.execute("SELECT COUNT(*) FROM chunks").fetchone()[0] == 0
    finally:
        ro.close()


def test_cmd_build_stages_atomically_and_preserves_existing_db_on_error(
        tmp_path, monkeypatch):
    """Direct `askthedocs build` stages through a temporary directory so
    a build error or interrupt never unlinks or corrupts a live database."""
    import json
    from askthedocs import build as build_mod
    from askthedocs import cli, corpus

    repo = tmp_path / "SOLPS-ITER"
    repo.mkdir()
    manifest_p = tmp_path / "corpus.json"
    manifest_p.write_text(
        json.dumps({"schema": corpus.SCHEMA, "files": [], "heads": {}}),
        encoding="utf-8")
    out_dir = tmp_path / "store"
    out_dir.mkdir()
    db_p = out_dir / "askthedocs.db"
    summary_p = out_dir / "build_summary.json"
    switches_p = out_dir / "switches.json"
    db_p.write_text("LIVE DB BYTES", encoding="utf-8")
    summary_p.write_text('{"old": true}', encoding="utf-8")
    switches_p.write_text('{"old": true}', encoding="utf-8")

    seen_db_paths: list[Path] = []

    def failing_build(manifest, repos, db_path, summary_path, **kw):
        seen_db_paths.append(Path(db_path))
        # write into whatever db_path we were given, then fail mid-build
        Path(db_path).write_text("PARTIAL CORRUPT", encoding="utf-8")
        raise OSError(28, "No space left on device", str(db_path))

    monkeypatch.setattr(cli, "_repos_from",
                        lambda args, allow_missing=False: {"SOLPS-ITER": repo})
    monkeypatch.setattr(build_mod, "build", failing_build)

    rc = cli.main([
        "build", "--manifest", str(manifest_p),
        "--db", str(db_p), "--summary", str(summary_p),
        "--switches", str(switches_p),
    ])
    assert rc == 1
    assert seen_db_paths and seen_db_paths[0].resolve() != db_p.resolve()
    assert db_p.read_text(encoding="utf-8") == "LIVE DB BYTES"
    assert summary_p.read_text(encoding="utf-8") == '{"old": true}'
    assert _hidden(out_dir) == []


def test_new_index_data_folder_created_with_0700(tmp_path, monkeypatch):
    """Creating a new index data folder sets 0700 permissions on POSIX."""
    import os
    if os.name == "nt":
        pytest.skip("POSIX permissions only")
    setup_mod, final, repo, _ = _swap_harness(monkeypatch, tmp_path)
    fresh = tmp_path / "brand-new-home"
    assert not fresh.exists()
    _build(setup_mod, repo, fresh)
    assert (fresh.stat().st_mode & 0o777) == 0o700


def _make_four_file_pairs(tmp_path: Path, name: str, *, with_old: bool = True):
    """Build four source files and four destination paths for swap tests."""
    root = tmp_path / name
    src_dir, dst_dir = root / "src", root / "dst"
    src_dir.mkdir(parents=True)
    dst_dir.mkdir(parents=True)
    names = ("askthedocs.db", "corpus.json", "build_summary.json",
             "switches.json")
    pairs = []
    for fname in names:
        s, d = src_dir / fname, dst_dir / fname
        s.write_text(f"NEW-{fname}", encoding="utf-8")
        if with_old:
            d.write_text(f"OLD-{fname}", encoding="utf-8")
        pairs.append((s, d))
    return dst_dir, names, pairs


def test_stage_and_swap_keeps_live_index_when_first_staging_create_fails(
        tmp_path, monkeypatch):
    """When copyfile raises ENOSPC before creating the first staging file,
    every live file of the existing index stays intact."""
    import errno
    import shutil
    from askthedocs import setup as setup_mod

    dst_dir, names, pairs = _make_four_file_pairs(tmp_path, "first_create")

    def refuse_create(src, dst):
        raise OSError(errno.ENOSPC, "No space left on device", str(dst))

    monkeypatch.setattr(shutil, "copyfile", refuse_create)
    with pytest.raises(OSError) as info:
        setup_mod.stage_and_swap(pairs)
    assert info.value.errno == errno.ENOSPC
    assert info.value.filename2 is None
    for fname in names:
        assert (dst_dir / fname).read_text(encoding="utf-8") == f"OLD-{fname}"
    assert _hidden(dst_dir) == []


def test_stage_and_swap_neighbours_staging_and_replace_rollbacks(
        tmp_path, monkeypatch):
    """Covers the three neighbouring swap failures: (1) third staging copy
    failing before create or after creating an empty file, (2) second
    replace failing over an existing index, and (3) first build failing
    after the first replace."""
    import errno
    import os
    import shutil
    from askthedocs import setup as setup_mod

    real_copyfile = shutil.copyfile
    real_replace = os.replace

    # (1a) Third staging copy fails BEFORE creating its staging file
    dst1a, names, pairs1a = _make_four_file_pairs(tmp_path, "third_before")
    calls = 0

    def fail_third_before(src, dst):
        nonlocal calls
        calls += 1
        if calls == 3:
            raise OSError(errno.ENOSPC, "No space left on device", str(dst))
        return real_copyfile(src, dst)

    monkeypatch.setattr(shutil, "copyfile", fail_third_before)
    with pytest.raises(OSError):
        setup_mod.stage_and_swap(pairs1a)
    for fname in names:
        assert (dst1a / fname).read_text(encoding="utf-8") == f"OLD-{fname}"
    assert _hidden(dst1a) == []

    # (1b) Third staging copy fails AFTER creating an empty staging file
    dst1b, _, pairs1b = _make_four_file_pairs(tmp_path, "third_empty")
    calls = 0

    def fail_third_empty(src, dst):
        nonlocal calls
        calls += 1
        if calls == 3:
            Path(dst).write_bytes(b"")
            raise OSError(errno.ENOSPC, "No space left on device",
                          str(src), None, str(dst))
        return real_copyfile(src, dst)

    monkeypatch.setattr(shutil, "copyfile", fail_third_empty)
    with pytest.raises(OSError) as info1b:
        setup_mod.stage_and_swap(pairs1b)
    assert info1b.value.filename2 is not None
    for fname in names:
        assert (dst1b / fname).read_text(encoding="utf-8") == f"OLD-{fname}"
    assert _hidden(dst1b) == []

    monkeypatch.setattr(shutil, "copyfile", real_copyfile)

    # (2) Second replace fails over an existing index: first is restored
    dst2, _, pairs2 = _make_four_file_pairs(tmp_path, "second_replace")
    rcalls = 0

    def fail_second_replace(src, dst):
        nonlocal rcalls
        rcalls += 1
        if rcalls == 2:
            raise OSError(errno.EACCES, "Permission denied", str(dst))
        return real_replace(src, dst)

    monkeypatch.setattr(os, "replace", fail_second_replace)
    with pytest.raises(OSError):
        setup_mod.stage_and_swap(pairs2)
    for fname in names:
        assert (dst2 / fname).read_text(encoding="utf-8") == f"OLD-{fname}"
    assert _hidden(dst2) == []

    # (3) First build (no old index) fails at second replace: first is removed
    dst3, _, pairs3 = _make_four_file_pairs(
        tmp_path, "first_build_replace", with_old=False)
    rcalls = 0
    with pytest.raises(OSError):
        setup_mod.stage_and_swap(pairs3)
    assert list(dst3.iterdir()) == []


def test_setup_and_runtime_paths_create_private_0700_dirs(
        tmp_path, monkeypatch):
    """Fresh setup, redirected nested homes, and runtime/launch creators
    make new askthedocs folders at 0700 while keeping ~/.local,
    ~/.local/share, and preexisting folders at their own mode."""
    import os
    import stat
    if os.name == "nt":
        pytest.skip("POSIX permissions only")

    from askthedocs import cli, floor, launch, locate, runtime
    from tests.conftest import make_checkout

    old_umask = os.umask(0o022)
    try:
        repos_root = make_checkout(tmp_path)
        xml = (repos_root / "SOLPS-ITER" / "modules" / "B2.5" / "src"
               / "documentation" / "b2input.xml")
        xml.parent.mkdir(parents=True, exist_ok=True)
        xml.write_text("<parameters><module name='b2mn.dat'/></parameters>\n", encoding="utf-8")
        monkeypatch.setenv("SOLPS_REPOS_ROOT", str(repos_root))

        # 1. Fresh default setup: share is 0700, shared XDG parents keep 0755.
        h_def = tmp_path / "home_default"
        h_def.mkdir()
        monkeypatch.setenv("HOME", str(h_def))
        locate.set_index_home(None)
        assert cli.main(["setup"]) == 0
        share = h_def / ".local" / "share" / "askthedocs"
        assert stat.S_IMODE(share.stat().st_mode) == 0o700
        assert stat.S_IMODE((h_def / ".local").stat().st_mode) == 0o755
        assert stat.S_IMODE((h_def / ".local" / "share").stat().st_mode) == 0o755
        assert stat.S_IMODE((share / floor.RECORD_NAME).stat().st_mode) == 0o644

        # 2. Redirected nested home: created parents and leaf are 0700;
        #    share holding index-home.txt is 0700; index-home.txt is 0644.
        h_red = tmp_path / "home_redirect"
        h_red.mkdir()
        monkeypatch.setenv("HOME", str(h_red))
        locate.set_index_home(None)
        nested = h_red / "custom_parent" / "nested_home"
        assert cli.main(["setup", "--home", str(nested)]) == 0
        assert stat.S_IMODE(nested.parent.stat().st_mode) == 0o700
        assert stat.S_IMODE(nested.stat().st_mode) == 0o700
        red_share = h_red / ".local" / "share" / "askthedocs"
        assert stat.S_IMODE(red_share.stat().st_mode) == 0o700
        assert stat.S_IMODE(
            (red_share / locate.HOME_POINTER_NAME).stat().st_mode) == 0o644

        # 3. Preexisting 0755 folder keeps 0755 (not chmodded).
        existing = tmp_path / "existing_home"
        existing.mkdir(mode=0o755)
        os.chmod(existing, 0o755)
        floor.ensure_private_dir(existing)
        assert stat.S_IMODE(existing.stat().st_mode) == 0o755

        # 4. launch._write_redirect_file, service_log_path, runtime.write_record
        h_redir = tmp_path / "home_redir_file"
        h_redir.mkdir()
        monkeypatch.setenv("HOME", str(h_redir))
        locate.set_index_home(None)
        rfile = launch._write_redirect_file("http://127.0.0.1:28960/?ign=abc")
        assert stat.S_IMODE(rfile.parent.stat().st_mode) == 0o700
        assert stat.S_IMODE(rfile.stat().st_mode) == 0o600

        h_log = tmp_path / "home_log"
        h_log.mkdir()
        monkeypatch.setenv("HOME", str(h_log))
        locate.set_index_home(None)
        logp = launch.service_log_path()
        assert stat.S_IMODE(logp.parent.stat().st_mode) == 0o700

        h_rec = tmp_path / "home_rec"
        h_rec.mkdir()
        monkeypatch.setenv("HOME", str(h_rec))
        locate.set_index_home(None)
        recp = runtime.record_path()
        runtime.write_record(recp, {
            "address": "127.0.0.1", "port": 28960, "pid": os.getpid(),
            "ign": "x", "start_tag": "tag1",
            "started_at": "2026-12-04T00:00:00Z",
        })
        assert stat.S_IMODE(recp.parent.stat().st_mode) == 0o700
        assert stat.S_IMODE(recp.stat().st_mode) == 0o600
    finally:
        os.umask(old_umask)
        locate.set_index_home(None)


def test_corpus_and_build_refuse_read_only_home_and_keep_live_manifest_on_full_disk(
        tmp_path, monkeypatch, capsys):
    """askthedocs corpus and build print one clean error line on a 0555
    home (no traceback), and corpus.write_manifest writes atomically so
    an ENOSPC mid-write keeps the existing live corpus.json intact with
    no leftover .tmp file."""
    import errno
    import json
    import os
    from askthedocs import cli, corpus, locate
    from tests.conftest import make_checkout

    repos_root = make_checkout(tmp_path)
    it = repos_root / "SOLPS-ITER"
    (it / "doc" / "solps").mkdir(parents=True)
    (it / "doc" / "solps" / "note.tex").write_text(
        "\\section{Note}\nHello SOLPS.\n", encoding="utf-8")
    xml = it / "modules" / "B2.5" / "src" / "documentation" / "b2input.xml"
    xml.parent.mkdir(parents=True, exist_ok=True)
    xml.write_text("<parameters><module name='b2mn.dat'/></parameters>\n",
                   encoding="utf-8")
    monkeypatch.setenv("SOLPS_REPOS_ROOT", str(repos_root))

    writable = tmp_path / "writable"
    writable.mkdir()
    m_path = writable / "corpus.json"
    assert cli.main(["corpus", "--out", str(m_path)]) == 0
    capsys.readouterr()

    # 1. Read-only (0555) home: corpus and build both exit 1 with one line.
    if os.name != "nt" and not (hasattr(os, "geteuid") and os.geteuid() == 0):
        ro = tmp_path / "ro_home"
        ro.mkdir()
        ro.chmod(0o555)
        try:
            rc_c = cli.main(["corpus", "--home", str(ro)])
            err_c = capsys.readouterr().err
            assert rc_c == 1
            assert "Traceback" not in err_c
            assert str(ro) in err_c

            rc_b = cli.main(["build", "--home", str(ro),
                             "--manifest", str(m_path)])
            err_b = capsys.readouterr().err
            assert rc_b == 1
            assert "Traceback" not in err_b
            assert str(ro) in err_b
        finally:
            ro.chmod(0o755)
            locate.set_index_home(None)

    # 2. Full disk mid-dump: live corpus.json stays intact, no .tmp left.
    live_dir = tmp_path / "live_dir"
    live_dir.mkdir()
    live = live_dir / "corpus.json"
    original = '{"schema": "askthedocs/corpus/2", "old": true}\n'
    live.write_text(original, encoding="utf-8")

    def fail_dump(obj, fh, **kw):
        fh.write('{"partial": "CORRUPTED')
        fh.flush()
        raise OSError(errno.ENOSPC, "No space left on device", str(live))

    monkeypatch.setattr(json, "dump", fail_dump)
    rc_full = cli.main(["corpus", "--out", str(live)])
    err_full = capsys.readouterr().err
    assert rc_full == 1
    assert "Traceback" not in err_full
    assert "No space left on device" in err_full
    assert live.read_text(encoding="utf-8") == original
    assert list(live_dir.glob("*.tmp")) == []
    assert [p.name for p in live_dir.iterdir()] == ["corpus.json"]


def test_failure_sentence_prefers_destination_filename2_on_copy_errors(
        tmp_path):
    import errno
    import sqlite3
    from askthedocs import setup

    final = tmp_path / "index-home"
    src = tmp_path / "tmp-build" / "askthedocs.db"
    dst = final / ".askthedocs.db.host.123.staging"

    # Copy error with both filename (source) and filename2 (destination):
    # names the index home, never the temporary source folder.
    copy_exc = OSError(errno.ENOSPC, "No space left on device",
                       str(src), None, str(dst))
    sent = setup.failure_sentence(copy_exc, final)
    assert f"at {final}" in sent, sent
    assert str(src.parent) not in sent, sent

    # Single-name error: names that folder (stripping leading dot-file).
    one_exc = OSError(errno.ENOSPC, "No space left on device", str(dst))
    sent_one = setup.failure_sentence(one_exc, final)
    assert f"at {final}" in sent_one, sent_one

    # No-name error (SQLite): names the temporary folder for the index home.
    sql_exc = sqlite3.OperationalError("database or disk is full")
    sent_sql = setup.failure_sentence(sql_exc, final)
    assert "temporary folder" in sent_sql and str(final) in sent_sql, sent_sql
