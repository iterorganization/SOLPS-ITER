"""The reindex events stream (the push wire): one Server-Sent
Events connection per page replaces the 2 s poll.  The stream is
driven through the stub-child seam - frames land with test-controlled
timing, so the wire is pinned deterministically; the REAL child is
exercised end to end by the rebuild tests in the wire suite.  Pinned
here: the snapshot-then-delta contract with an exact diff (events vs
the frames actually written), mid-run adoption, the terminal close +
idempotent reconnect, the failed terminal, the keepalive, two streams
on one job (multi-tab) with the once-only verdict, and GET /reindex's
poll shape unchanged beside the stream."""

import json
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from askthedocs import service
from askthedocs.setup import run_setup
from tests.conftest import (NO_STREAM_ON_310, make_indexable_checkout,
                            service_client)


# a stub rebuild child speaking the real child's wire protocol with a
# TEST-SCRIPTED frame sequence: every frame lands atomically, and the
# cadence is chosen so the stream's sampler (4x per second) surely
# observes every frame exactly once - 1.0 s of start-up grace before
# the first write (so the running snapshot serves the supervisor's
# empty frame, deterministically), then one frame per 0.4 s.  With
# --fail the run ends in the failure record instead of the summary
_SCRIPTED_CHILD = """\
import json, os, sys, time
from pathlib import Path

a = sys.argv[1:]

def val(flag):
    return Path(a[a.index(flag) + 1]) if flag in a else None

def write(path, doc):
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(doc), encoding="utf-8")
    os.replace(tmp, path)

time.sleep(1.0)
for frame in json.loads(val("--frame-script").read_text(encoding="utf-8")):
    write(val("--frame-file"), frame)
    time.sleep(0.4)
if "--fail" in a:
    write(val("--result-file"),
          {"ok": False, "error": "the named failure (doc/broken.rst)"})
    sys.exit(1)
write(val("--result-file"),
      {"ok": True, "duration_s": 0.1, "chunks": {"total": 7},
       "db_sha256": "0" * 64, "carry": {"legs": []}})
"""


def _built(tmp_path: Path) -> tuple[TestClient, object]:
    """A service over a REAL mini-build (gate + build + store)."""
    root = make_indexable_checkout(tmp_path / "tree")
    share = tmp_path / "share"
    run_setup(root / "SOLPS-ITER", share=share, install_icon=False)
    repos = {"SOLPS-ITER": root / "SOLPS-ITER"}
    app = service.create_app(db_path=share / "askthedocs.db", repos=repos)
    return service_client(app), app


def _scripted_child(monkeypatch, tmp_path: Path, frames: list[list[str]],
                    *, fail: bool = False) -> None:
    """Swap the reindex child for the frame-scripted stub (the same
    spawn seam the real child goes through; the protocol is
    identical)."""
    script = tmp_path / "scripted-child.py"
    script.write_text(_SCRIPTED_CHILD, encoding="utf-8")
    frames_file = tmp_path / "frames.json"
    frames_file.write_text(json.dumps(frames), encoding="utf-8")
    extra = ["--fail"] if fail else []

    def argv(legs, build_dir, final_dir, carry_from, frame_file,
             result_file):
        return [sys.executable, str(script),
                "--frame-file", str(frame_file),
                "--result-file", str(result_file),
                "--frame-script", str(frames_file), *extra]

    monkeypatch.setattr(service, "_child_argv", argv)


# the scripted frame sequence: an in-place change (the category row
# and the counters), growth (the current-file/page line a slow PDF
# shows), and a shrink back (the stage settles, the line folds away)
_FRAMES = [
    ["Askthedocs indexation in progress", "----",
     "queued    SOLPS-ITER documents 9 files",
     "total: 0/9 files indexed, elapsed 1s",
     "  indexing SOLPS-ITER 1/9 files [####------] 11%"],
    ["Askthedocs indexation in progress", "----",
     "indexing  SOLPS-ITER documents 9 files",
     "total: 4/9 files indexed, elapsed 5s",
     "  indexing SOLPS-ITER 4/9 files [########---] 44%",
     "  reading doc/manual.pdf (1.2 MB) [####------] 45/812 pages"],
    ["Askthedocs indexation in progress", "----",
     "indexed   SOLPS-ITER documents 9 files",
     "total: 9/9 files indexed, elapsed 9s",
     "  indexing SOLPS-ITER 9/9 files [##########] 100%"],
    ["Askthedocs indexation in progress", "----",
     "indexed   SOLPS-ITER documents 9 files",
     "settled: the store write"],
]


def _read_event(lines) -> tuple[str, dict | None]:
    """Consume one SSE message from the response's line iterator: the
    event name and the parsed data payload.  Keepalive comment lines
    (": keepalive") may interleave and are skipped - they must never
    reach a consumer."""
    name, data = None, None
    for line in lines:
        if line.startswith(":"):
            continue
        if line.startswith("event: "):
            name = line[len("event: "):]
        elif line.startswith("data: "):
            data = json.loads(line[len("data: "):])
        elif line == "" and name is not None:
            return name, data
    raise AssertionError("stream ended before an event arrived")


def _apply(state: list[str], delta: dict) -> list[str]:
    """Apply one delta the client's way: set every changed line, then
    resize to the delta's length (the reconstruction the diff pin
    compares against the frames actually written)."""
    out = list(state)
    for change in delta["lines"]:
        while len(out) <= change["i"]:
            out.append("")
        out[change["i"]] = change["text"]
    del out[delta["length"]:]
    return out


_POLL_SHAPE = {"status", "started_at", "finished_at", "duration_s",
               "error", "chunks_total", "db_sha256_8", "carried_legs",
               "skipped_sources", "drifted_legs", "update_notice", "frame"}


@NO_STREAM_ON_310
def test_snapshot_then_deltas_then_terminal_and_the_diff_is_exact(
        tmp_path, monkeypatch):
    client, app = _built(tmp_path)
    _scripted_child(monkeypatch, tmp_path, _FRAMES)
    # the stream attaches while idle: push replaces poll for the chip
    # too, so a job started anywhere announces itself on this stream
    with client.stream("GET", "/reindex/events") as response:
        assert response.headers["content-type"].startswith(
            "text/event-stream")
        lines = response.iter_lines()
        name, payload = _read_event(lines)
        assert name == "snapshot" and payload["status"] == "idle"
        assert payload["frame"] == []
        assert set(payload) == _POLL_SHAPE   # the snapshot is the poll
        #                                     shape verbatim
        started = client.post("/reindex", params={"force": True})
        assert started.status_code == 202
        name, payload = _read_event(lines)
        assert name == "snapshot" and payload["status"] == "running"
        assert payload["frame"] == []        # the supervisor's empty
        #                                      first frame
        states: list[list[str]] = [[]]
        while True:
            name, payload = _read_event(lines)
            if name == "done":
                break
            assert name == "delta"
            states.append(_apply(states[-1], payload))
        # every frame the child wrote is reproduced by the deltas,
        # exactly and in order, none skipped, none invented - the diff
        # pin: the events ARE the frame file
        assert states == [[], *_FRAMES]
        # the terminal carries the closing summary: the job state in
        # the poll shape plus the post-job verdict this connection
        # earned (the verdict, now the closing event)
        assert payload["status"] == "done"
        assert payload["chunks_total"] == 7
        assert payload["frame"] == _FRAMES[-1]
        assert payload["verdict"]["status"] == "current"
        assert (payload["verdict"]["build_corpus_state"]
                == payload["verdict"]["current_corpus_state"])
        # after the terminal the stream is CLOSED - the browser's
        # auto-reconnect can never resurrect the finished job from
        # THIS connection
        with pytest.raises(StopIteration):
            next(lines)


def test_mid_run_connect_adopts_the_running_job(tmp_path, monkeypatch):
    client, app = _built(tmp_path)
    _scripted_child(monkeypatch, tmp_path, _FRAMES)
    assert client.post("/reindex",
                       params={"force": True}).status_code == 202
    # a page opened while the job runs: the FIRST thing the stream
    # says is a running snapshot carrying a true frame, and it follows
    # the same job to the same terminal
    with client.stream("GET", "/reindex/events") as response:
        lines = response.iter_lines()
        name, payload = _read_event(lines)
        assert name == "snapshot" and payload["status"] == "running"
        assert payload["frame"] in ([], *_FRAMES)
        last = payload["frame"]
        while True:
            name, payload = _read_event(lines)
            if name == "done":
                break
            last = _apply(last, payload)
        assert payload["frame"] == last == _FRAMES[-1]


def test_reconnect_at_a_settled_slot_answers_the_terminal_again(
        tmp_path, monkeypatch):
    client, app = _built(tmp_path)
    _scripted_child(monkeypatch, tmp_path, _FRAMES)
    assert client.post("/reindex",
                       params={"force": True}).status_code == 202
    # watch one job land on a stream of its own
    with client.stream("GET", "/reindex/events") as response:
        lines = response.iter_lines()
        while True:
            name, first = _read_event(lines)
            if name == "done":
                break
    # a fresh connection at the settled slot: the SAME terminal event,
    # once more, idempotent - and the stream closes again.  The
    # verdict is not replayed (consumed by the terminal that earned
    # it), and the browser's auto-reconnect loop dies here because the
    # event says finished, never restarted
    with client.stream("GET", "/reindex/events") as response:
        lines = response.iter_lines()
        name, again = _read_event(lines)
        assert name == "done"
        assert again["chunks_total"] == first["chunks_total"]
        assert again["frame"] == first["frame"]
        assert again["verdict"] is None
        with pytest.raises(StopIteration):
            next(lines)
    # a SECOND job claimed while a page has no stream: the next stream
    # to connect sees it running (the chip never needs the poll), and
    # a failing child crosses the boundary as the named error on the
    # failed terminal
    _scripted_child(monkeypatch, tmp_path, _FRAMES[:1], fail=True)
    assert client.post("/reindex",
                       params={"force": True}).status_code == 202
    with client.stream("GET", "/reindex/events") as response:
        lines = response.iter_lines()
        name, payload = _read_event(lines)
        assert name == "snapshot" and payload["status"] == "running"
        while True:
            name, payload = _read_event(lines)
            if name == "failed":
                break
            assert name == "delta"
        assert "broken.rst" in payload["error"]
        assert payload["verdict"] is None    # no verdict on failure -
        #                                       the next check re-hashes
        with pytest.raises(StopIteration):
            next(lines)


@NO_STREAM_ON_310
def test_an_idle_stream_keeps_alive_on_comments(tmp_path, monkeypatch):
    client, app = _built(tmp_path)
    monkeypatch.setattr(service, "_EVENT_KEEPALIVE_S", 0.2)
    with client.stream("GET", "/reindex/events") as response:
        assert response.headers["cache-control"] == "no-cache"
        lines = response.iter_lines()
        name, _ = _read_event(lines)
        assert name == "snapshot"
        # comment lines arrive while nothing changes: liveness for
        # proxies and the browser, zero payload for the page (and the
        # reader above skips them silently elsewhere)
        comments = 0
        for line in lines:
            if line.startswith(":"):
                comments += 1
            if comments >= 2:
                break
        assert comments >= 2, "no keepalive comments on an idle stream"


@NO_STREAM_ON_310
def test_two_streams_one_job_and_one_verdict(tmp_path, monkeypatch):
    client, app = _built(tmp_path)
    frames = _FRAMES[:2]
    _scripted_child(monkeypatch, tmp_path, frames)
    # two tabs, two streams, one job: each connection gets the whole
    # lifecycle independently (no broadcast bookkeeping server-side).
    # The two streams are drained one after the other - the test
    # client advances a stream's generator only while that response is
    # being read (a harness artifact; one event loop serves every
    # stream in deployment) - so what is pinned is each stream's own
    # contract: its running snapshot whenever its generator samples
    # the job, the deltas from there, and the SAME terminal
    with client.stream("GET", "/reindex/events") as a, \
            client.stream("GET", "/reindex/events") as b:
        lines_a, lines_b = a.iter_lines(), b.iter_lines()
        for lines in (lines_a, lines_b):
            name, payload = _read_event(lines)
            assert name == "snapshot" and payload["status"] == "idle"
        assert client.post("/reindex",
                           params={"force": True}).status_code == 202
        verdicts = []
        terminals = []
        for lines in (lines_a, lines_b):
            while True:
                name, payload = _read_event(lines)
                if name in ("done", "failed"):
                    verdicts.append(payload["verdict"])
                    terminals.append(payload)
                    break
        for payload in terminals:
            assert payload["status"] == "done"
            assert payload["chunks_total"] == 7
            assert payload["frame"] == frames[-1]
        # identical summaries, the verdict excepted: both tabs settle
        # on the same job truth
        strip = [{k: v for k, v in t.items() if k != "verdict"}
                 for t in terminals]
        assert strip[0] == strip[1]
        # both open tabs watched the job, so both receive the post-job
        # verdict on their terminal event
        assert all(v is not None and v["status"] == "current"
                   for v in verdicts), verdicts


@NO_STREAM_ON_310
def test_the_stream_refuses_like_the_poll_and_stands_beside_it(
        tmp_path, monkeypatch):
    # no store anywhere: the stream answers the same named 503 the
    # other data routes carry (never a hang, never a crash)
    def none_found():
        raise FileNotFoundError("no store anywhere")
    monkeypatch.setattr(service.locate, "resolve_db", none_found)
    gone = service_client(service.create_app(repos={}))
    assert gone.get("/reindex/events").status_code == 503
    # an explicit-but-absent store: the stream follows the poll's own
    # semantics - GET /reindex answers idle because it never touches
    # the db, and so does the stream
    absent = service_client(service.create_app(
        db_path=tmp_path / "absent.db", repos={}))
    with absent.stream("GET", "/reindex/events") as response:
        name, payload = _read_event(response.iter_lines())
        assert name == "snapshot" and payload["status"] == "idle"
    # and the poll's own shape is untouched by the stream's arrival:
    # mid-run it answers the same ten fields as ever
    client, app = _built(tmp_path)
    _scripted_child(monkeypatch, tmp_path, _FRAMES)
    assert client.post("/reindex",
                       params={"force": True}).status_code == 202
    deadline = time.monotonic() + 30
    job = None
    while time.monotonic() < deadline:
        job = client.get("/reindex").json()
        if job["status"] in ("done", "failed") or job["frame"]:
            break
        time.sleep(0.1)
    assert set(job) == _POLL_SHAPE
    assert job["status"] == "running" and job["frame"] in _FRAMES


# ---------------------------------------- the display's thread
# The frame file is written atomically, and a write that fails leaves
# no temporary file.  When the display's thread dies (a home that
# fills during the once-a-second frame write), it says so in one line:
# the child's error stream, the result record, the service log.

def test_a_frame_write_that_fails_leaves_no_temporary_file(tmp_path, monkeypatch):
    from askthedocs import reindexjob

    def no_room(self, data, *args, **kw):
        # half the document lands, then the disk is full
        with open(self, "w", encoding="utf-8") as handle:
            handle.write(data[: len(data) // 2])
        raise OSError(28, "No space left on device", str(self))

    monkeypatch.setattr(Path, "write_text", no_room)
    with pytest.raises(OSError):
        reindexjob.write_json_atomic(tmp_path / ".reindex-frame.json", ["a"])
    assert list(tmp_path.iterdir()) == []


def _failing_frame_writes(monkeypatch, fail_in_main_thread: bool = False):
    """write_json_atomic as the child sees it when the home fills: the
    FRAME file cannot be written (the result record still can)."""
    import threading
    from askthedocs import reindexjob
    real = reindexjob.write_json_atomic

    def flaky(path, document):
        if path.name == ".reindex-frame.json" and (
                fail_in_main_thread
                or threading.current_thread() is not threading.main_thread()):
            raise OSError(28, "No space left on device", str(path))
        return real(path, document)

    monkeypatch.setattr(reindexjob, "write_json_atomic", flaky)


def test_the_display_thread_says_one_line_when_it_dies(tmp_path, monkeypatch, capfd):
    import threading
    from askthedocs import reindexjob
    from askthedocs.progress import Progress

    _failing_frame_writes(monkeypatch)
    # called as the child calls it, in a thread of its own
    thread = threading.Thread(
        target=reindexjob._stream_frames,
        args=(Progress(capture=True), tmp_path / ".reindex-frame.json",
              threading.Event()),
        daemon=True)
    thread.start()
    thread.join(timeout=30)
    assert not thread.is_alive()
    err = capfd.readouterr().err
    assert len([ln for ln in err.splitlines() if ln.strip()]) == 1, err
    assert err.startswith("the progress display of the rebuild stopped "
                          "(No space left on device); the build goes on "
                          "and its result record says how it ended"), err
    assert list(tmp_path.iterdir()) == []


def test_the_result_record_carries_the_line_of_a_dead_display_thread(
        tmp_path, monkeypatch, capfd):
    import json
    import time
    from askthedocs import reindexjob

    _failing_frame_writes(monkeypatch)

    def quick_build(repos, *, bar, build_dir, final_dir, carry_from, **kw):
        time.sleep(1.5)  # long enough for the thread to try the frame
        return ({"chunks": {"total": 1, "per_cluster": {}, "per_source": {}},
                 "sources": {"extracted": [], "failed": []}}, None)

    monkeypatch.setattr(reindexjob.setup_mod, "run_index_build", quick_build)
    frame, result = tmp_path / ".reindex-frame.json", tmp_path / ".reindex-result.json"
    rc = reindexjob.main([
        "--leg", f"SOLPS-ITER={tmp_path / 'SOLPS-ITER'}",
        "--final-dir", str(tmp_path),
        "--frame-file", str(frame), "--result-file", str(result)])
    assert rc == 0
    record = json.loads(result.read_text(encoding="utf-8"))
    assert record["ok"] is True
    assert record["stream_error"].startswith(
        "the progress display of the rebuild stopped"), record
    assert "the progress display of the rebuild stopped" in capfd.readouterr().err
    # the closing frame landed (the main thread's write is not affected)
    assert json.loads(frame.read_text(encoding="utf-8")) == []
    assert not [p for p in tmp_path.iterdir() if p.name.endswith(".tmp")]


def test_a_killed_child_is_reported_by_its_own_end_never_by_an_earlier_run(
        tmp_path, monkeypatch):
    """The result record of an earlier run is removed before a child
    starts: a child that a kill ends writes no record, and the job
    reports the exit code, not the error of the run before."""
    import json
    db_path = tmp_path / "askthedocs.db"
    db_path.write_bytes(b"not a db")
    result_file = tmp_path / ".reindex-result.json"
    result_file.write_text(json.dumps(
        {"ok": False, "error": "OLD FAILURE: a pathological PDF",
         "duration_s": 1}))
    stub = [sys.executable, "-c",
            "import os, signal; os.kill(os.getpid(), signal.SIGKILL)"]
    monkeypatch.setattr(service, "_child_argv", lambda *a, **k: stub)
    job = service._ReindexJob()
    assert job.begin(["SOLPS-ITER"])
    gate = service._CorpusGate()
    gate.claim_job()
    service._run_reindex(job, db_path, {"SOLPS-ITER": tmp_path}, gate)
    assert job.status == "failed"
    error = job.error or ""
    assert "exited with code -9" in error, error
    assert "OLD FAILURE" not in error, error
    assert not result_file.exists()


def test_the_service_log_names_a_display_thread_that_died_in_the_child(
        tmp_path, monkeypatch, caplog):
    import logging
    line = ("the progress display of the rebuild stopped (No space left "
            "on device); the build goes on and its result record says "
            "how it ended")
    stub = [sys.executable, "-c",
            "import json, sys\n"
            "json.dump({'ok': True, 'stream_error': sys.argv[1]},\n"
            "          open(sys.argv[2], 'w'))\n",
            line, str(tmp_path / ".reindex-result.json")]
    monkeypatch.setattr(service, "_child_argv", lambda *a, **k: stub)
    db_path = tmp_path / "askthedocs.db"
    db_path.write_bytes(b"not a db")
    job = service._ReindexJob()
    assert job.begin(["SOLPS-ITER"])
    gate = service._CorpusGate()
    gate.claim_job()
    with caplog.at_level(logging.INFO, logger="askthedocs.service"):
        service._run_reindex(job, db_path, {"SOLPS-ITER": tmp_path}, gate)
    assert job.status == "done", job.error
    said = [r.getMessage() for r in caplog.records
            if "the progress display of the rebuild stopped" in r.getMessage()]
    assert said == [line], [r.getMessage() for r in caplog.records]


def test_an_unwritable_store_folder_fails_the_job_and_releases_the_gate(
        tmp_path, monkeypatch):
    """An OSError before the child starts (read-only or full index
    folder at the frame reset) ends the job as failed with one clean
    sentence and releases the gate so the service stays responsive."""
    import errno
    import threading

    def boom(*_a, **_k):
        raise PermissionError(errno.EACCES, "Permission denied",
                              str(tmp_path / ".reindex-frame.json"))

    monkeypatch.setattr(service, "write_json_atomic", boom)
    db_path = tmp_path / "askthedocs.db"
    db_path.write_bytes(b"not a db")
    job = service._ReindexJob()
    assert job.begin(["SOLPS-ITER"])
    gate = service._CorpusGate()
    gate.claim_job()
    uncaught: list[BaseException] = []

    def runner():
        try:
            service._run_reindex(job, db_path, {"SOLPS-ITER": tmp_path}, gate)
        except BaseException as exc:  # noqa: BLE001
            uncaught.append(exc)

    t = threading.Thread(target=runner)
    t.start()
    t.join(timeout=5)
    assert not t.is_alive()
    assert uncaught == [], uncaught
    assert job.status == "failed", job.status
    assert not gate.job_running()
    assert "Permission denied" in (job.error or ""), job.error
    # a second job can now start (not permanently locked at 409)
    assert job.begin(["SOLPS-ITER"])


def test_reindexjob_guards_result_and_frame_writes_against_oserror(
        tmp_path, monkeypatch, capfd):
    """When the home is full or read-only, reindexjob.main never dumps a
    traceback writing the result or closing frame: it prints one clean
    line and returns the right exit code (1 on failed build, 0 when the
    swap already landed)."""
    import errno
    from askthedocs import reindexjob

    def fail_write(*_a, **_k):
        raise PermissionError(errno.EACCES, "Permission denied",
                              str(tmp_path / ".reindex-result.json"))

    monkeypatch.setattr(reindexjob, "write_json_atomic", fail_write)
    frame = tmp_path / ".reindex-frame.json"
    result = tmp_path / ".reindex-result.json"

    # Failure path: build fails AND result_file cannot be written -> rc 1,
    # clean one-line failure on stderr, no traceback.
    def fail_build(*_a, **_k):
        raise RuntimeError(
            "error: the index build stopped: Permission denied at /ro; "
            "the previous index stands unchanged")

    monkeypatch.setattr(reindexjob.setup_mod, "run_index_build", fail_build)
    rc_fail = reindexjob.main([
        "--leg", f"SOLPS-ITER={tmp_path / 'SOLPS-ITER'}",
        "--final-dir", str(tmp_path),
        "--frame-file", str(frame), "--result-file", str(result)])
    err_fail = capfd.readouterr().err
    assert rc_fail == 1
    assert "Traceback" not in err_fail, err_fail
    assert "the index build stopped: Permission denied" in err_fail, err_fail

    # Success path: build succeeds, frame/result write fails -> rc 0,
    # clean one-line note on stderr, no traceback.
    def ok_build(*_a, **_k):
        return ({"chunks": {"total": 1, "per_cluster": {}, "per_source": {}},
                 "sources": {"extracted": [], "failed": []}}, None)

    monkeypatch.setattr(reindexjob.setup_mod, "run_index_build", ok_build)
    rc_ok = reindexjob.main([
        "--leg", f"SOLPS-ITER={tmp_path / 'SOLPS-ITER'}",
        "--final-dir", str(tmp_path),
        "--frame-file", str(frame), "--result-file", str(result)])
    err_ok = capfd.readouterr().err
    assert rc_ok == 0
    assert "Traceback" not in err_ok, err_ok
    assert "Permission denied" in err_ok, err_ok


def test_failed_reindex_cleans_up_child_output_files(tmp_path, monkeypatch):
    """Even when a rebuild child fails, .reindex-child.out and .err are
    removed after the failure message is captured."""
    stub = [sys.executable, "-c",
            "import sys; print('out-line'); "
            "print('child boom', file=sys.stderr); sys.exit(2)"]
    monkeypatch.setattr(service, "_child_argv", lambda *a, **k: stub)
    db_path = tmp_path / "askthedocs.db"
    db_path.write_bytes(b"not a db")
    job = service._ReindexJob()
    assert job.begin(["SOLPS-ITER"])
    gate = service._CorpusGate()
    gate.claim_job()
    service._run_reindex(job, db_path, {"SOLPS-ITER": tmp_path}, gate)
    assert job.status == "failed"
    assert "child boom" in (job.error or ""), job.error
    assert not (tmp_path / ".reindex-child.out").exists()
    assert not (tmp_path / ".reindex-child.err").exists()


def test_two_distinct_stream_peers_both_receive_verdict_and_locked_fail():
    """Two tabs on different sockets both receive the post-job verdict
    without wiping it for each other, and _ReindexJob.fail/out never
    exposes status='failed' with error=None."""
    gate = service._CorpusGate()
    out = service.StatusOut(
        status="current", build_corpus_state="a", current_corpus_state="a",
        build_sources=1, build_by_kind={"corpus": 1},
        drift=service.DriftOut(new=[], changed=[], removed=[]))
    tab1, tab2 = ("127.0.0.1", 51001), ("127.0.0.1", 51002)
    gate.note_stream(tab1)
    gate.note_stream(tab2)
    gate.stash_verdict(out)
    v1 = gate.take_verdict(tab1)
    v2 = gate.take_verdict(tab2)
    assert v1 is not None and v1.status == "current"
    assert v2 is not None and v2.status == "current"
    # a new job clears any leftover verdict
    gate.claim_job()
    assert gate.take_verdict(tab1) is None

    # concurrent reader never sees status='failed' with error=None
    import threading
    job = service._ReindexJob()
    saw_torn: list[str] = []
    stop = threading.Event()

    def reader():
        while not stop.is_set():
            snap = job.out(frame=[])
            if snap.status == "failed" and snap.error is None:
                saw_torn.append("failed without error")
            if snap.status == "done" and snap.chunks_total is None:
                saw_torn.append("done without chunks_total")

    t = threading.Thread(target=reader, daemon=True)
    t.start()
    try:
        for _ in range(200):
            job.begin(["SOLPS-ITER"])
            job.fail("disk full")
            job.begin(["SOLPS-ITER"])
            job.finish({"chunks": {"total": 7}, "db_sha256": "abcd1234"})
    finally:
        stop.set()
        t.join(timeout=5)
    assert saw_torn == []


def test_reindex_releases_gate_once_before_status_flip_on_every_path(
        tmp_path, monkeypatch):
    """Every exit path of _run_reindex releases the gate exactly once
    before flipping the job status, so a new job claimed at the flip is
    never released by the ending thread."""
    db_path = tmp_path / "askthedocs.db"
    db_path.write_bytes(b"not a db")
    repos = {"SOLPS-ITER": tmp_path}

    # 1. Ordinary success: released once, next job can claim and stays held
    stub_ok = [sys.executable, "-c",
               "import json, sys\n"
               "json.dump({'ok': True, 'chunks': {'total': 1}}, "
               "open(sys.argv[1], 'w'))\n",
               str(tmp_path / ".reindex-result.json")]
    monkeypatch.setattr(service, "_child_argv", lambda *a, **k: stub_ok)
    gate = service._CorpusGate()
    releases = 0
    real_release = gate.release_job

    def count_release():
        nonlocal releases
        releases += 1
        real_release()

    gate.release_job = count_release  # type: ignore[method-assign]
    job = service._ReindexJob()
    assert job.begin(["SOLPS-ITER"])
    gate.claim_job()
    orig_finish = job.finish

    def finish_and_reclaim(rec):
        assert not gate.job_running()
        orig_finish(rec)
        gate.claim_job()

    job.finish = finish_and_reclaim  # type: ignore[method-assign]
    service._run_reindex(job, db_path, repos, gate)
    assert releases == 1
    assert gate.job_running()
    real_release()
    assert not gate.job_running()

    # 2. Child failed: released once before job.fail, reclaim survives
    stub_fail = [sys.executable, "-c", "import sys; sys.exit(7)"]
    monkeypatch.setattr(service, "_child_argv", lambda *a, **k: stub_fail)
    for label, setup_patch in [
        ("child-failed", None),
        ("oserror", ("subprocess", OSError("spawn failed"))),
        ("exception", ("frame", RuntimeError("unexpected boom"))),
    ]:
        gate2 = service._CorpusGate()
        rel_n = 0
        real_rel2 = gate2.release_job

        def count_rel2():
            nonlocal rel_n
            rel_n += 1
            real_rel2()

        gate2.release_job = count_rel2  # type: ignore[method-assign]
        job2 = service._ReindexJob()
        assert job2.begin(["SOLPS-ITER"])
        gate2.claim_job()
        orig_fail = job2.fail

        def fail_and_reclaim(msg, _orig=orig_fail, _g=gate2):
            assert not _g.job_running()
            _orig(msg)
            _g.claim_job()

        job2.fail = fail_and_reclaim  # type: ignore[method-assign]
        with monkeypatch.context() as mp:
            if setup_patch and setup_patch[0] == "subprocess":
                def boom_popen(*_a, **_k):
                    raise setup_patch[1]
                mp.setattr(service.subprocess, "Popen", boom_popen)
            elif setup_patch and setup_patch[0] == "frame":
                def boom_frame(*_a, **_k):
                    raise setup_patch[1]
                mp.setattr(service, "write_json_atomic", boom_frame)
            service._run_reindex(job2, db_path, repos, gate2)
        assert rel_n == 1, label
        assert gate2.job_running(), label
        real_rel2()


def test_failed_web_rebuild_logs_error_and_child_output_then_cleans_files(
        tmp_path, monkeypatch, caplog):
    """A failed rebuild logs its failure sentence at ERROR and the
    child's last lines at WARNING, then removes the captured output
    files; a successful rebuild emits no ERROR line."""
    import logging

    db_path = tmp_path / "askthedocs.db"
    db_path.write_bytes(b"not a db")
    repos = {"SOLPS-ITER": tmp_path}

    stub_fail = [sys.executable, "-c",
                 "import sys; print('stdout note'); "
                 "print('stderr boom', file=sys.stderr); sys.exit(7)"]
    monkeypatch.setattr(service, "_child_argv", lambda *a, **k: stub_fail)
    job = service._ReindexJob()
    assert job.begin(["SOLPS-ITER"])
    gate = service._CorpusGate()
    gate.claim_job()
    with caplog.at_level(logging.INFO, logger="askthedocs.service"):
        service._run_reindex(job, db_path, repos, gate)
    assert job.status == "failed"
    errors = [r.getMessage() for r in caplog.records
              if r.levelno == logging.ERROR]
    warnings = [r.getMessage() for r in caplog.records
                if r.levelno == logging.WARNING]
    assert any("exited with code 7" in m for m in errors), errors
    assert any("stderr boom" in m for m in warnings), warnings
    assert not (tmp_path / ".reindex-child.out").exists()
    assert not (tmp_path / ".reindex-child.err").exists()

    # Neighbour: a successful rebuild emits no ERROR line and cleans files
    caplog.clear()
    stub_ok = [sys.executable, "-c",
               "import json, sys\n"
               "json.dump({'ok': True, 'chunks': {'total': 3}, "
               "'update_notice': 'updated ok'}, open(sys.argv[1], 'w'))\n",
               str(tmp_path / ".reindex-result.json")]
    monkeypatch.setattr(service, "_child_argv", lambda *a, **k: stub_ok)
    job2 = service._ReindexJob()
    assert job2.begin(["SOLPS-ITER"])
    gate2 = service._CorpusGate()
    gate2.claim_job()
    with caplog.at_level(logging.INFO, logger="askthedocs.service"):
        service._run_reindex(job2, db_path, repos, gate2)
    assert job2.status == "done"
    assert [r for r in caplog.records if r.levelno == logging.ERROR] == []
    assert any("updated ok" in r.getMessage() for r in caplog.records
               if r.levelno == logging.INFO)
    assert not (tmp_path / ".reindex-child.out").exists()
    assert not (tmp_path / ".reindex-child.err").exists()
