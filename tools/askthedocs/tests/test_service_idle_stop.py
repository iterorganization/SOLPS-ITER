"""The background checks of a running service: one thread that asks
two questions once a second. Has the service been idle for the whole
idle time? Does its record still name it? A yes stops the service the
clean way, and never while a rebuild runs. Use is a request the user
caused: the event stream of an open tab is not use."""

import threading
import time

from askthedocs import runtime, service
from tests.conftest import NO_STREAM_ON_310, make_store, service_client

IGN = bytes(range(32))


def _first_event(client) -> str:
    with client.stream("GET", "/reindex/events") as response:
        for line in response.iter_lines():
            if line.startswith("event: "):
                return line[len("event: "):]
    raise AssertionError("the stream ended before its first event")


def _watching(application, stops) -> tuple[object, threading.Thread]:
    """The background thread over *application*, ticking fast."""
    application.state.stop = lambda: stops.append(1)
    watcher = service._Housekeeping(application)
    thread = threading.Thread(target=watcher.run, daemon=True)
    thread.start()
    return watcher, thread


def test_the_idle_time_is_four_hours_by_default():
    application = service.create_app(ign=IGN)
    assert application.state.session.idle_timeout == 14400


def test_the_service_stops_itself_once_after_the_idle_time(
        monkeypatch):
    monkeypatch.setattr(service._Housekeeping, "INTERVAL_S", 0.02)
    application = service.create_app(ign=IGN, idle_timeout=60)
    watcher = service._Housekeeping(application)
    assert watcher.decision() is None            # it just started
    application.state.session.last_use = time.monotonic() - 61
    assert watcher.decision() == service._Housekeeping.IDLE
    stops: list[int] = []
    _watcher, thread = _watching(application, stops)
    thread.join(timeout=5)
    assert stops == [1]
    assert not thread.is_alive()                 # stopped, then ended


def test_a_request_the_user_caused_starts_the_idle_time_again(tmp_path):
    application = service.create_app(ign=IGN, idle_timeout=60)
    client = service_client(application)
    watcher = service._Housekeeping(application)
    application.state.session.last_use = time.monotonic() - 61
    assert watcher.decision() == service._Housekeeping.IDLE
    assert client.get("/session").status_code == 200
    assert watcher.decision() is None
    assert time.monotonic() - application.state.session.last_use < 5


@NO_STREAM_ON_310
def test_the_stream_of_an_open_tab_is_not_use(tmp_path):
    # over a store: the stream is refused without one
    application = service.create_app(db_path=make_store(tmp_path / "share"),
                                     repos={}, ign=IGN, idle_timeout=60)
    client = service_client(application)
    application.state.session.last_use = time.monotonic() - 61
    before = application.state.session.last_use
    assert _first_event(client) == "snapshot"
    assert application.state.session.last_use == before
    assert (service._Housekeeping(application).decision()
            == service._Housekeeping.IDLE)


def test_the_service_never_stops_while_a_rebuild_runs():
    application = service.create_app(ign=IGN, idle_timeout=60)
    application.state.session.last_use = time.monotonic() - 61
    watcher = service._Housekeeping(application)
    application.state.gate.claim_job()
    assert watcher.decision() is None
    # the stop waits until the rebuild has landed
    application.state.gate.release_job()
    assert watcher.decision() == service._Housekeeping.IDLE


def test_zero_switches_the_idle_stop_off():
    application = service.create_app(ign=IGN, idle_timeout=0)
    application.state.session.last_use = time.monotonic() - 10 ** 6
    watcher = service._Housekeeping(application)
    assert watcher.decision() is None
    assert watcher.wanted() is False


def test_a_service_whose_record_names_another_service_stops_itself(
        tmp_path):
    # two starts at once: the record holds the service that wrote
    # last, and the other one gives way
    path = tmp_path / "runtime.json"
    application = service.create_app(ign=IGN, idle_timeout=0,
                                     record_path=path, start_tag="mine")
    watcher = service._Housekeeping(application)
    assert watcher.wanted() is True          # no idle time, a record
    assert watcher.decision() is None        # no record yet
    record = {"address": "127.0.0.1", "port": 18400, "pid": 4242,
              "ign": IGN.hex(), "start_tag": "mine",
              "started_at": "2026-11-25T20:40:02+00:00"}
    runtime.write_record(path, record)
    assert watcher.decision() is None        # still its own record
    runtime.write_record(path, dict(record, start_tag="a-later-start",
                                    pid=4343))
    assert watcher.decision() == service._Housekeeping.SUPERSEDED
    path.unlink()
    assert watcher.decision() is None        # no record: nothing to say


def test_one_failed_check_never_ends_the_others(monkeypatch):
    monkeypatch.setattr(service._Housekeeping, "INTERVAL_S", 0.02)
    application = service.create_app(ign=IGN, idle_timeout=60)
    stops: list[int] = []
    watcher, thread = _watching(application, stops)

    def failing_check():
        raise RuntimeError("one check went wrong")

    monkeypatch.setattr(watcher, "decision", failing_check)
    time.sleep(0.2)
    assert thread.is_alive()                 # it keeps checking
    assert stops == []
    monkeypatch.setattr(watcher, "decision",
                        lambda: service._Housekeeping.IDLE)
    thread.join(timeout=5)
    assert stops == [1]


def test_a_service_that_cannot_stop_itself_says_so_and_ends_quietly(
        monkeypatch, caplog):
    monkeypatch.setattr(service._Housekeeping, "INTERVAL_S", 0.02)
    application = service.create_app(ign=IGN, idle_timeout=60)
    application.state.session.last_use = time.monotonic() - 61
    watcher = service._Housekeeping(application)
    thread = threading.Thread(target=watcher.run, daemon=True)
    with caplog.at_level("ERROR", logger="askthedocs.service"):
        thread.start()
        thread.join(timeout=5)
    assert not thread.is_alive()
    assert "cannot stop itself" in caplog.text


def test_the_checks_run_while_the_service_is_up_and_end_with_it(
        tmp_path, monkeypatch):
    monkeypatch.setattr(service._Housekeeping, "INTERVAL_S", 0.02)
    application = service.create_app(ign=IGN, idle_timeout=0.05)
    stops: list[int] = []
    application.state.stop = lambda: stops.append(1)
    with service_client(application):
        deadline = time.monotonic() + 5
        while not stops and time.monotonic() < deadline:
            time.sleep(0.02)
        assert stops == [1]
    time.sleep(0.1)
    assert stops == [1]                      # nothing after the stop


def test_removed_record_stops_orphan_while_read_error_only_warns(
        tmp_path, monkeypatch, caplog):
    """A runtime record missing on consecutive checks stops an orphan
    service as SUPERSEDED, whereas an unreadable record (e.g. locked
    folder or transient I/O error) logs a warning and keeps the service
    running."""
    import os
    share = tmp_path / "share"
    share.mkdir()
    path = share / "runtime.json"
    record = {"address": "127.0.0.1", "port": 28983, "pid": 4242,
              "ign": IGN.hex(), "start_tag": "mine",
              "started_at": "2026-12-04T00:00:00+00:00"}
    runtime.write_record(path, record)
    application = service.create_app(ign=IGN, idle_timeout=0,
                                     record_path=path, start_tag="mine")
    watcher = service._Housekeeping(application)
    assert watcher.decision() is None

    # Transient read error (non-FileNotFoundError OSError): warn, never stop.
    if os.name != "nt" and not (hasattr(os, "geteuid") and os.geteuid() == 0):
        share.chmod(0o000)
        try:
            with caplog.at_level("WARNING", logger="askthedocs.service"):
                for _ in range(3):
                    assert watcher.decision() is None
            assert "could not read runtime record" in caplog.text
        finally:
            share.chmod(0o755)

    # Record removed (FileNotFoundError): first check tolerates, second stops.
    path.unlink()
    assert watcher.decision() is None
    assert watcher.decision() == service._Housekeeping.SUPERSEDED


def test_startup_verdict_runs_in_background_for_entrypoint_only(
        tmp_path, monkeypatch):
    """Starting through service.main does not block server.run() on a
    slow startup freshness hash, and a test app built via create_app
    directly never launches the background hash thread."""
    called = threading.Event()
    release = threading.Event()
    verdict_calls: list[object] = []

    def slow_verdict(db_path):
        verdict_calls.append(db_path)
        called.set()
        release.wait(timeout=5)

    monkeypatch.setattr(service, "_startup_verdict", slow_verdict)

    # 1. Direct create_app (tests): lifespan never runs _startup_verdict.
    plain_app = service.create_app(ign=IGN, idle_timeout=0)
    with service_client(plain_app):
        time.sleep(0.05)
    assert verdict_calls == []

    # 2. Entry point flag set: lifespan returns at once while verdict runs
    #    in its daemon thread.
    entry_app = service.create_app(ign=IGN, idle_timeout=0)
    entry_app.state.run_startup_verdict = True
    entry_app.state.startup_verdict_db = tmp_path / "db.sqlite"
    t0 = time.monotonic()
    with service_client(entry_app) as client:
        assert time.monotonic() - t0 < 2.0
        assert called.wait(timeout=2.0)
        assert client.get("/openapi.json").status_code == 200
        release.set()
    assert verdict_calls == [tmp_path / "db.sqlite"]
