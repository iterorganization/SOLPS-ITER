"""The two commands of the running service, ``askthedocs open`` and
``askthedocs stop``. Both find the user's own service through its
record and never through a port. No service runs here: a stand-in
answers for it, with one record, its answer to the instance check,
its rebuild state, and a count of the stop requests it received.
Everything else is synthetic except the packaged client, which the
certificate-digest test (in test_web_client_copy.py) pins to the
recorded build."""

import errno
import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

import askthedocs
from askthedocs import cli, launch, locate


# ------------------------------------------------- web-client resolution

def test_static_resolves_to_the_packaged_client(tmp_path, monkeypatch):
    # from an empty directory, no env, no checkout beside: the
    # package's own copy answers (the pip install carries it)
    monkeypatch.delenv("ASKTHEDOCS_STATIC", raising=False)
    monkeypatch.chdir(tmp_path)
    static = launch.resolve_static()
    assert static is not None
    assert (static / "index.html").is_file()
    assert static.parent == Path(askthedocs.__file__).resolve().parent


def test_static_env_outranks_everything(tmp_path, monkeypatch):
    custom = tmp_path / "custom-client"
    custom.mkdir()
    (custom / "index.html").write_text("custom", encoding="utf-8")
    monkeypatch.setenv("ASKTHEDOCS_STATIC", str(custom))
    monkeypatch.chdir(tmp_path)
    assert launch.resolve_static() == custom


def test_static_ignores_cwd_and_keeps_the_packaged_copy(
        tmp_path, monkeypatch):
    # a planted web directory under the launch folder cannot replace the
    # installed certified client; ASKTHEDOCS_STATIC is the explicit override
    beside = tmp_path / "askthedocs" / "src" / "askthedocs" / "web"
    beside.mkdir(parents=True)
    (beside / "index.html").write_text("planted", encoding="utf-8")
    monkeypatch.delenv("ASKTHEDOCS_STATIC", raising=False)
    monkeypatch.chdir(tmp_path)
    static = launch.resolve_static()
    assert static is not None
    assert static != beside
    assert static.parent == Path(askthedocs.__file__).resolve().parent


# ------------------------------------------------------- the service stand-in

IGN = "ab" * 32
RUNNING_PORT = 8990
RUNNING_PID = 4242

#: the refusal a store-blind service answers with (its own words; the
#: web client's error card swallows them, the terminal must not)
BLIND_REASON = ("no askthedocs index on this machine yet:\n"
                "1. $ASKTHEDOCS_DB environment variable\n"
                "2. ./askthedocs-db/askthedocs.db beside the launch\n"
                "3. the index home\nfix: run `askthedocs setup`")


def _record(port: int = RUNNING_PORT,
            start_tag: str = "tag-of-the-running-service") -> dict:
    """A record as the running service wrote it."""
    return {"address": "127.0.0.1", "port": port, "pid": RUNNING_PID,
            "ign": IGN, "start_tag": start_tag,
            "started_at": "2026-11-25T20:40:02+00:00"}


class _Started:
    """A service process the commands started: it never ran, and it is
    still running as far as the commands can tell."""

    def poll(self):
        return None

    def wait(self, timeout=None):
        return 0


class Service:
    """The stand-in for the runtime module and for a started service.
    ``record`` is the record on disk (None: none was written),
    ``answers`` whether the recorded service answers the instance
    check, ``job`` its rebuild state, ``accepts`` and ``stops`` what
    it does with a stop request, ``serves_on`` the port a start lands
    on, ``writes_tag`` the tag a start writes into the record."""

    def __init__(self, *, record=None, answers=True, job=None,
                 accepts=True, stops=True, serves_on=None,
                 writes_tag=None):
        self.record = record
        self.answers = answers
        self.job = job
        self.accepts = accepts
        self.stops = stops
        self.serves_on = serves_on
        self.writes_tag = writes_tag
        self.stop_requests = 0
        self.starts: list[tuple[int, float, str]] = []
        self.opened: list[str] = []

    def install(self, monkeypatch, tmp_path, *, static,
                page_answers=200, search_answers=(200, "")) -> "Service":
        monkeypatch.setattr(launch.runtime, "record_path",
                            lambda: tmp_path / "runtime.json")
        monkeypatch.setattr(launch.runtime, "read_record",
                            lambda path: self.record)
        monkeypatch.setattr(launch.runtime, "instance", self._instance)
        monkeypatch.setattr(launch.runtime, "job_state",
                            lambda record: self.job)
        monkeypatch.setattr(launch.runtime, "request_shutdown",
                            self._stop_request)
        monkeypatch.setattr(launch, "open_browser",
                            lambda url: self.opened.append(url) is None)
        monkeypatch.setattr(launch, "_http_status",
                            lambda url, timeout=3.0: page_answers)
        monkeypatch.setattr(launch, "_probe_search",
                            lambda record: search_answers)
        monkeypatch.setattr(launch, "resolve_static", lambda: static)
        monkeypatch.setattr(launch, "_web_stack_present", lambda: True)
        monkeypatch.setattr(launch, "spawn_service", self._start)
        return self

    def _instance(self, record):
        if not self.answers:
            return None
        return {"service": "askthedocs", "pid": record["pid"]}

    def _stop_request(self, record):
        self.stop_requests += 1
        if not self.accepts:
            return 0
        if self.stops:
            self.answers = False
        return 202

    def _start(self, first_port, host, idle_timeout, start_tag):
        """A start that spawns nothing: the 'new service' writes the
        record a moment later, with the tag it was given."""
        self.starts.append((first_port, idle_timeout, start_tag))
        self.record = _record(port=self.serves_on or first_port,
                              start_tag=self.writes_tag or start_tag)
        self.answers = True
        return _Started(), Path("service.log"), None


def _world(monkeypatch, tmp_path, service: Service, **looks) -> Service:
    service.install(monkeypatch, tmp_path, **looks)
    return service


def _ign_address(port: int) -> str:
    return f"http://127.0.0.1:{port}/?ign={IGN}"


# ---------------------------------------------------------------- open: start

def test_open_starts_a_service_on_the_default_port_and_opens_the_page(
        tmp_path, monkeypatch, capsys):
    service = _world(monkeypatch, tmp_path, Service(), static=tmp_path)
    assert launch.open_cmd() == 0
    first_port, idle_timeout, start_tag = service.starts[0]
    assert first_port == 18400
    assert idle_timeout == 14400.0
    assert len(start_tag) == 32
    assert service.opened == [_ign_address(18400)]
    out = capsys.readouterr().out
    assert "open: http://127.0.0.1:18400/" in out
    assert "service log: service.log" in out
    # the ign stays out of the terminal when a browser opened
    assert IGN not in out


def test_the_address_with_the_ign_is_printed_only_when_no_browser_opened(
        tmp_path, monkeypatch, capsys):
    service = _world(monkeypatch, tmp_path, Service(), static=tmp_path)
    monkeypatch.setattr(launch, "open_browser", lambda url: False)
    assert launch.open_cmd() == 0
    out = capsys.readouterr().out
    assert "no browser could be opened" in out
    assert _ign_address(18400) in out


def test_a_port_given_on_the_command_line_is_the_first_one_tried(
        tmp_path, monkeypatch, capsys):
    service = _world(monkeypatch, tmp_path, Service(), static=tmp_path)
    assert launch.open_cmd(18410) == 0
    assert service.starts[0][0] == 18410
    assert service.opened == [_ign_address(18410)]


def test_the_idle_time_reaches_the_service_and_zero_switches_it_off(
        tmp_path, monkeypatch, capsys):
    service = _world(monkeypatch, tmp_path, Service(), static=tmp_path)
    assert launch.open_cmd(idle_timeout=0) == 0
    assert service.starts[0][1] == 0.0
    service.answers = False
    assert launch.open_cmd(idle_timeout=90) == 0
    assert service.starts[1][1] == 90.0


def test_a_negative_idle_time_is_refused_before_anything_starts(
        tmp_path, monkeypatch, capsys):
    service = _world(monkeypatch, tmp_path, Service(), static=tmp_path)
    assert launch.open_cmd(idle_timeout=-1) == 1
    assert service.starts == []
    assert "--idle-timeout must be 0 or more" in capsys.readouterr().err


def test_open_without_a_web_client_never_opens_the_browser(
        tmp_path, monkeypatch, capsys):
    service = _world(monkeypatch, tmp_path, Service(), static=None)
    assert launch.open_cmd(18400) == 0
    assert service.opened == []
    out = capsys.readouterr().out
    assert "api: http://127.0.0.1:18400/ (API only)" in out
    assert IGN not in out


# ------------------------------------------------------- the service log
#
# The log holds every search typed into the page and every passage
# opened, so it is readable by its owner alone. These tests run the
# real start of a service in a private home, from an empty folder: the
# process is a stand-in, the log is real.

def _log_folder(tmp_path, monkeypatch) -> tuple[Path, list[dict]]:
    """An empty folder as the one `open` runs in, under a private home
    whose data folder does not exist yet. A start of the service
    spawns a stand-in process and records what it was given. Returns
    the path of the log, in the data folder, and that record."""
    launch_dir = tmp_path / "launch"
    launch_dir.mkdir()
    monkeypatch.chdir(launch_dir)
    monkeypatch.delenv("ASKTHEDOCS_STATIC", raising=False)
    starts: list[dict] = []

    def stand_in(cmd, **kwargs):
        starts.append(kwargs)
        return _Started()

    monkeypatch.setattr(launch.subprocess, "Popen", stand_in)
    return locate.user_share() / launch.SERVICE_LOG, starts


def _mode(path: Path) -> int:
    return stat.S_IMODE(os.stat(path).st_mode)


def _refuse_a_permission_change(monkeypatch) -> None:
    def refuse(fd, mode):
        raise PermissionError(errno.EPERM, "Operation not permitted")

    monkeypatch.setattr(launch.os, "fchmod", refuse)


needs_permission_bits = pytest.mark.skipif(
    os.name == "nt", reason="Windows has no permission bits")
needs_a_permission_change = pytest.mark.skipif(
    not hasattr(os, "fchmod"),
    reason="this system cannot change the permissions of a file")


def test_the_log_lives_in_the_data_folder_never_in_the_launch_folder(
        tmp_path, monkeypatch):
    # the log holds the user's searches: it goes to the askthedocs
    # data folder, beside the record, and that folder is made when it
    # does not exist. Nothing lands in the folder `open` ran in, so a
    # checkout stays as it was
    log, _starts = _log_folder(tmp_path, monkeypatch)
    assert not log.parent.exists()
    launch_dir = Path.cwd()
    _child, log_path, note = launch.spawn_service(
        18400, "127.0.0.1", 14400.0, "a-start-tag")
    assert log_path == log
    assert log.is_file() and note is None
    assert list(launch_dir.iterdir()) == []


@needs_permission_bits
def test_a_new_service_log_is_readable_by_its_owner_alone(
        tmp_path, monkeypatch):
    log, starts = _log_folder(tmp_path, monkeypatch)
    # the usual default on a shared computer: a new file is readable
    # by everyone
    old = os.umask(0o022)
    try:
        _child, log_path, note = launch.spawn_service(
            18400, "127.0.0.1", 14400.0, "a-start-tag")
    finally:
        os.umask(old)
    assert log_path == log
    assert _mode(log) == 0o600
    assert note is None
    # the service writes to that one file through both of its
    # streams, and the command closes its own handle on it
    assert starts[0]["stdout"] is starts[0]["stderr"]
    assert starts[0]["stdout"].closed


@needs_permission_bits
def test_a_log_left_by_an_earlier_start_is_made_private_at_the_next_one(
        tmp_path, monkeypatch):
    log, _starts = _log_folder(tmp_path, monkeypatch)
    log.parent.mkdir(parents=True)
    log.write_text("an earlier start wrote here\n", encoding="utf-8")
    log.chmod(0o644)
    _child, log_path, note = launch.spawn_service(
        18400, "127.0.0.1", 14400.0, "a-start-tag")
    assert log_path == log
    assert _mode(log) == 0o600
    assert note is None
    # the log is appended to, never replaced
    assert log.read_text(encoding="utf-8") == "an earlier start wrote here\n"


@needs_a_permission_change
def test_a_new_log_needs_no_change_of_permissions(tmp_path, monkeypatch):
    # a new log is created with the protection, so it never depends
    # on a later change that a system could refuse
    log, _starts = _log_folder(tmp_path, monkeypatch)
    _refuse_a_permission_change(monkeypatch)
    _child, log_path, note = launch.spawn_service(
        18400, "127.0.0.1", 14400.0, "a-start-tag")
    assert log_path == log
    assert note is None
    assert _mode(log) == 0o600


@needs_a_permission_change
def test_the_service_starts_when_the_log_cannot_be_made_private(
        tmp_path, monkeypatch, capsys):
    # the log of an earlier start is not the user's own, or the
    # system refuses the change: the start goes ahead and says so
    log, starts = _log_folder(tmp_path, monkeypatch)
    log.parent.mkdir(parents=True)
    log.write_text("earlier lines\n", encoding="utf-8")
    log.chmod(0o644)
    real_spawn = launch.spawn_service
    _world(monkeypatch, tmp_path, Service(), static=tmp_path)
    monkeypatch.setattr(launch, "spawn_service", real_spawn)
    monkeypatch.setattr(launch, "_await_start",
                        lambda tag, child: ("started", _record()))
    _refuse_a_permission_change(monkeypatch)
    assert launch.open_cmd() == 0
    assert len(starts) == 1                  # the service was started
    out = capsys.readouterr().out
    notes = [line for line in out.splitlines() if line.startswith("note: ")]
    assert notes == [f"note: the service log {log} could not be made "
                     "readable by you alone (Operation not permitted). "
                     "The service starts anyway and writes to it."]
    assert f"service log: {log}" in out
    assert f"open: http://127.0.0.1:{RUNNING_PORT}/" in out
    assert _mode(log) == 0o644               # nothing else changed
    assert log.read_text(encoding="utf-8") == "earlier lines\n"


needs_a_folder_that_refuses = pytest.mark.skipif(
    os.name == "nt" or not hasattr(os, "geteuid") or os.geteuid() == 0,
    reason="needs permission bits and a user who is not root")


def _real_spawn(monkeypatch, tmp_path) -> None:
    """The world of `open` with the real start of the service (the
    log is made; the process is the stand-in of ``_log_folder``)."""
    real_spawn = launch.spawn_service
    _world(monkeypatch, tmp_path, Service(), static=tmp_path)
    monkeypatch.setattr(launch, "spawn_service", real_spawn)


@needs_a_folder_that_refuses
def test_open_answers_a_data_folder_that_cannot_be_made_with_one_sentence(
        tmp_path, monkeypatch, capsys):
    # the data folder must exist before a service can be logged. When
    # the system refuses to make it (a quota that is full, a folder
    # without the right to write), `open` names the folder and the
    # reason, starts nothing and exits 1
    log, starts = _log_folder(tmp_path, monkeypatch)
    share_parent = log.parent.parent
    share_parent.mkdir(parents=True)
    share_parent.chmod(0o500)
    try:
        _real_spawn(monkeypatch, tmp_path)
        assert launch.open_cmd() == 1
    finally:
        share_parent.chmod(0o700)
    err = capsys.readouterr().err
    assert "Traceback" not in err
    assert (f"error: the askthedocs data folder cannot be made or "
            f"written ({log.parent}): ") in err
    assert "Permission denied" in err
    assert "The service is not started." in err
    assert starts == []
    # the advice fits the reason: a permission asks for the right to
    # write, not for room
    assert "Get the right to write in that folder" in err, err


def test_open_answers_a_log_that_cannot_be_opened_with_one_sentence(
        tmp_path, monkeypatch, capsys):
    # the data folder exists but the log cannot be opened in it (here
    # its place is taken by a folder; on a cluster a full quota does
    # the same): the same sentence, and nothing is started
    log, starts = _log_folder(tmp_path, monkeypatch)
    log.parent.mkdir(parents=True)
    log.mkdir()
    _real_spawn(monkeypatch, tmp_path)
    assert launch.open_cmd() == 1
    err = capsys.readouterr().err
    assert "Traceback" not in err
    assert (f"error: the askthedocs data folder cannot be made or "
            f"written ({log.parent}): ") in err
    assert "The service is not started." in err
    assert starts == []


# ------------------------------------------------ open: attach to a service

def test_open_attaches_to_the_service_that_is_already_running(
        tmp_path, monkeypatch, capsys):
    service = _world(monkeypatch, tmp_path, Service(record=_record()),
                     static=tmp_path)
    assert launch.open_cmd() == 0
    assert service.starts == []            # nothing is started twice
    assert service.opened == [_ign_address(RUNNING_PORT)]
    out = capsys.readouterr().out
    assert ("askthedocs already running: opening "
            f"http://127.0.0.1:{RUNNING_PORT}/") in out
    assert IGN not in out


def test_a_record_left_by_a_dead_service_starts_a_new_one(
        tmp_path, monkeypatch, capsys):
    service = _world(monkeypatch, tmp_path,
                     Service(record=_record(), answers=False),
                     static=tmp_path)
    assert launch.open_cmd() == 0
    assert len(service.starts) == 1


def test_the_port_option_applies_when_a_service_starts(
        tmp_path, monkeypatch, capsys):
    service = _world(monkeypatch, tmp_path, Service(record=_record()),
                     static=tmp_path)
    assert launch.open_cmd(18411) == 0
    assert service.starts == []
    out = capsys.readouterr().out
    assert (f"note: the running service is on port {RUNNING_PORT}. "
            "--port applies when a service starts") in out


def test_the_idle_time_option_applies_when_a_service_starts(
        tmp_path, monkeypatch, capsys):
    service = _world(monkeypatch, tmp_path, Service(record=_record()),
                     static=tmp_path)
    assert launch.open_cmd(idle_timeout=30) == 0
    assert service.starts == []
    assert ("note: --idle-timeout applies when a service starts"
            in capsys.readouterr().out)


def test_open_names_an_api_only_service_and_hands_over_the_restart(
        tmp_path, monkeypatch, capsys):
    # a service already up with no page mounted: plain open names it
    # and hands over the restart, instead of a browser trip to a bare
    # "not found" page
    service = _world(monkeypatch, tmp_path, Service(record=_record()),
                     static=None, page_answers=404)
    assert launch.open_cmd() == 0
    assert service.opened == []
    out = capsys.readouterr().out
    assert "API-only" in out
    assert "open --restart" in out


def test_a_taken_port_is_named_with_the_port_the_service_took(
        tmp_path, monkeypatch, capsys):
    service = _world(monkeypatch, tmp_path,
                     Service(serves_on=18401), static=tmp_path)
    assert launch.open_cmd() == 0
    assert ("port 18400 is taken by another program, so askthedocs "
            "serves on 18401.") in capsys.readouterr().out


def test_an_explicit_port_that_is_taken_is_called_out_loudly(
        tmp_path, monkeypatch, capsys):
    service = _world(monkeypatch, tmp_path,
                     Service(serves_on=18401), static=tmp_path)
    assert launch.open_cmd(18400) == 0
    assert service.starts[0][0] == 18400     # the walk starts there
    out = capsys.readouterr().out
    assert "PORT 18400 IS TAKEN, so askthedocs serves on 18401 instead." in out
    assert ("Anything that points at 18400 (a bookmark, a tunnel, a "
            "proxy) must point at 18401.") in out


def test_port_0_prints_the_served_address_and_nothing_about_a_taken_port(
        tmp_path, monkeypatch, capsys):
    # port 0 asks the system for any free port. Nobody held port 0, so
    # the start has nothing to report about a taken port: it prints
    # the address served
    service = _world(monkeypatch, tmp_path, Service(serves_on=58997),
                     static=tmp_path)
    assert launch.open_cmd(0) == 0
    assert service.starts[0][0] == 0          # the service is asked for 0
    assert service.opened == [_ign_address(58997)]
    out = capsys.readouterr().out
    assert "askthedocs serves on http://127.0.0.1:58997/" in out
    assert "open: http://127.0.0.1:58997/" in out
    assert "TAKEN" not in out
    assert "taken" not in out
    assert ":0/" not in out                   # the asked port is no address
    assert "starting askthedocs on" not in out


def test_port_0_without_a_web_client_names_the_served_address(
        tmp_path, monkeypatch, capsys):
    service = _world(monkeypatch, tmp_path, Service(serves_on=58997),
                     static=None)
    assert launch.open_cmd(0) == 0
    assert service.opened == []
    out = capsys.readouterr().out
    assert "askthedocs serves on http://127.0.0.1:58997/ (API only)" in out
    assert "api: http://127.0.0.1:58997/ (API only)" in out
    assert "taken" not in out.lower()


# ------------------------------------------- a service that cannot search

def test_open_names_a_service_that_cannot_search(tmp_path, monkeypatch,
                                                 capsys):
    # a running service whose index lookup sees nothing: its 503
    # carries the full named reason. Print it, hand over the restart,
    # and never open a browser onto the failing page
    service = _world(monkeypatch, tmp_path, Service(record=_record()),
                     static=None, search_answers=(503, BLIND_REASON))
    assert launch.open_cmd() == 0
    assert service.opened == []
    out = capsys.readouterr().out
    assert "running but cannot search" in out
    for line in BLIND_REASON.splitlines():
        assert line in out
    assert "open --restart" in out


def test_open_names_a_fresh_service_started_where_no_index_is_visible(
        tmp_path, monkeypatch, capsys):
    # the service was just started from THIS shell and still sees no
    # index: the remedy names the export, not only the restart
    service = _world(monkeypatch, tmp_path, Service(), static=None,
                     search_answers=(503, BLIND_REASON))
    assert launch.open_cmd() == 0
    assert service.opened == []
    out = capsys.readouterr().out
    assert "running but cannot search" in out
    assert "THIS shell" in out
    assert "open --restart" in out


def test_nothing_is_concluded_from_a_silent_probe(tmp_path, monkeypatch,
                                                  capsys):
    # an unanswered probe keeps the page opening: the page shows its
    # own state
    service = _world(monkeypatch, tmp_path, Service(record=_record()),
                     static=tmp_path, search_answers=None)
    assert launch.open_cmd() == 0
    assert service.opened == [_ign_address(RUNNING_PORT)]


# -------------------------------------------------- open --restart

def test_restart_stops_the_recorded_service_then_starts_a_fresh_one(
        tmp_path, monkeypatch, capsys):
    service = _world(monkeypatch, tmp_path, Service(record=_record()),
                     static=tmp_path)
    assert launch.open_cmd(restart=True) == 0
    assert service.stop_requests == 1
    assert len(service.starts) == 1
    out = capsys.readouterr().out
    assert ("stopped the service on port 8990 "
            "(process number 4242)") in out
    assert "starting fresh with the current environment" in out


def test_restart_refuses_while_a_rebuild_runs(tmp_path, monkeypatch,
                                              capsys):
    service = _world(monkeypatch, tmp_path, Service(
        record=_record(), job={"status": "running",
                               "started_at": "2026-11-25T20:00:00+00:00"}),
        static=tmp_path)
    assert launch.open_cmd(restart=True) == 1
    assert service.stop_requests == 0
    assert service.starts == []
    err = capsys.readouterr().err
    assert "a rebuild is running (started 2026-11-25T20:00:00+00:00)" in err
    assert "retry --restart when it lands" in err


def test_restart_with_nothing_running_only_starts(tmp_path, monkeypatch):
    service = _world(monkeypatch, tmp_path, Service(), static=tmp_path)
    assert launch.open_cmd(restart=True) == 0
    assert service.stop_requests == 0
    assert len(service.starts) == 1


# ---------------------------------------------------------------- stop

def test_stop_says_nothing_to_stop_when_no_service_runs(tmp_path,
                                                        monkeypatch,
                                                        capsys):
    _world(monkeypatch, tmp_path, Service(), static=None)
    assert launch.stop_cmd() == 0
    assert capsys.readouterr().out.strip() == "nothing to stop"


def test_stop_says_nothing_to_stop_for_a_record_left_by_a_dead_service(
        tmp_path, monkeypatch, capsys):
    _world(monkeypatch, tmp_path,
           Service(record=_record(), answers=False), static=None)
    assert launch.stop_cmd() == 0
    assert capsys.readouterr().out.strip() == "nothing to stop"


def test_stop_asks_the_recorded_service_to_stop(tmp_path, monkeypatch,
                                                capsys):
    service = _world(monkeypatch, tmp_path, Service(record=_record()),
                     static=None)
    assert launch.stop_cmd() == 0
    assert service.stop_requests == 1
    assert ("stopped the service on port 8990 (process number 4242)"
            in capsys.readouterr().out)


def test_stop_during_a_rebuild_stops_anyway_and_says_so(
        tmp_path, monkeypatch, capsys):
    service = _world(monkeypatch, tmp_path, Service(
        record=_record(), job={"status": "running",
                               "started_at": "2026-11-25T20:00:00+00:00"}),
        static=None)
    assert launch.stop_cmd() == 0
    assert service.stop_requests == 1
    out = capsys.readouterr().out
    assert "a rebuild is running (started 2026-11-25T20:00:00+00:00)" in out
    assert "the service stops anyway" in out


def test_a_service_that_does_not_accept_the_stop_is_named_for_a_stop_by_hand(
        tmp_path, monkeypatch, capsys):
    service = _world(monkeypatch, tmp_path,
                     Service(record=_record(), accepts=False),
                     static=None)
    assert launch.stop_cmd() == 1
    assert service.stop_requests == 1
    err = capsys.readouterr().err
    assert "did not accept the stop request" in err
    assert "Its process number is 4242; stop it by hand: kill 4242" in err


def test_a_service_still_up_after_the_wait_is_named_for_a_stop_by_hand(
        tmp_path, monkeypatch, capsys):
    service = _world(monkeypatch, tmp_path,
                     Service(record=_record(), stops=False), static=None)
    monkeypatch.setattr(launch, "STOP_TIMEOUT_S", 0.3)
    assert launch.stop_cmd() == 1
    err = capsys.readouterr().err
    assert "accepted the stop and is still running 0.3 seconds later" in err
    assert "stop it by hand: kill 4242" in err


# --------------------------------------- a start that does not come up

def test_a_service_that_ends_at_once_is_reported_with_its_exit_code(
        tmp_path, monkeypatch, capsys):
    service = _world(monkeypatch, tmp_path, Service(), static=tmp_path)

    class Ended(_Started):
        def poll(self):
            return 2

    monkeypatch.setattr(launch, "spawn_service",
                        lambda *args: (Ended(), Path("service.log"), None))
    assert launch.open_cmd() == 1
    err = capsys.readouterr().err
    assert "the service ended at once with exit code 2" in err
    assert "service.log" in err
    assert service.opened == []


def test_a_service_that_never_answers_is_reported(tmp_path, monkeypatch,
                                                  capsys):
    _world(monkeypatch, tmp_path, Service(), static=tmp_path)
    monkeypatch.setattr(launch, "_await_start",
                        lambda tag, child: ("timeout", None))
    assert launch.open_cmd() == 1
    assert "did not answer within 60 seconds" in capsys.readouterr().err


def test_two_starts_at_once_use_the_service_that_wrote_last(
        tmp_path, monkeypatch, capsys):
    # a double click on the icon: the record holds the service that
    # wrote after ours did. That one is used
    service = _world(monkeypatch, tmp_path,
                     Service(writes_tag="a-later-start"), static=tmp_path)
    assert launch.open_cmd() == 0
    assert service.opened == [_ign_address(18400)]
    assert ("a second start was on its way at the same moment; using "
            "the service already recorded on port 18400"
            in capsys.readouterr().out)


# ----------------------------------------------- what the commands never do

def test_the_commands_never_look_a_process_up_by_its_port():
    # no process list, no port table, no signal: the service is found
    # through its record and stops itself
    source = Path(launch.__file__).read_text(encoding="utf-8")
    for tool in ("lsof", "netstat", "taskkill", ".terminate(",
                 ".kill(", ".send_signal("):
        assert tool not in source, tool
    assert not hasattr(launch, "_pids_on_port")
    assert not hasattr(launch, "port_answers")


def test_the_browser_launch_shares_no_terminal_streams(monkeypatch):
    # on a headless cluster the browser complains for minutes about a
    # missing system bus; none of it is ours to print. The child gets
    # the null streams on every platform that spawns one
    calls = []

    class Opened:
        returncode = 0

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return Opened()

    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setattr(launch.subprocess, "run", fake_run)
    assert launch.open_browser("http://127.0.0.1:8997/") is True
    assert len(calls) == 1
    cmd, kwargs = calls[0]
    assert kwargs.get("stdout") is launch.subprocess.DEVNULL
    assert kwargs.get("stderr") is launch.subprocess.DEVNULL
    assert not kwargs.get("check", False)


def test_a_browser_that_cannot_start_is_reported_not_raised(monkeypatch):
    def no_opener(cmd, **kwargs):
        raise OSError("no browser on this machine")

    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setattr(launch.subprocess, "run", no_opener)
    assert launch.open_browser("http://127.0.0.1:8998/") is False


def test_stop_names_remote_host_when_record_is_from_another_node(
        tmp_path, monkeypatch, capsys):
    rec = _record()
    rec["hostname"] = "login99.cluster"
    _world(monkeypatch, tmp_path,
           Service(record=rec, answers=False), static=tmp_path)
    assert launch.stop_cmd() == 0
    out = capsys.readouterr().out.strip()
    assert out == (
        f"the recorded service runs on login99.cluster "
        f"(pid {RUNNING_PID}, port {RUNNING_PORT}); stop it there, or "
        "start a new one here with 'askthedocs open'"
    )


def test_the_refusal_of_open_gives_the_advice_that_fits_the_reason(
        tmp_path, monkeypatch, capsys):
    import errno
    # the start of the service fails on the system: the advice names
    # what is missing, room for a disk or a quota that is full, the
    # right to write for a permission
    _world(monkeypatch, tmp_path, Service(), static=tmp_path)
    share = locate.user_share()
    place = str(share / "runtime.json")
    for number, reason, advice in (
            (errno.ENOSPC, "No space left on device",
             "Make room in that folder, or ask your administrator."),
            (errno.EDQUOT, "Disc quota exceeded",
             "Make room in that folder, or ask your administrator."),
            (errno.EACCES, "Permission denied",
             "Get the right to write in that folder, or ask your "
             "administrator."),
            (errno.EPERM, "Operation not permitted",
             "Get the right to write in that folder, or ask your "
             "administrator."),
            (errno.EROFS, "Read-only file system",
             "Get the right to write in that folder, or ask your "
             "administrator.")):
        def refused(*a, _n=number, _r=reason, **k):
            raise OSError(_n, _r, place)
        monkeypatch.setattr(launch, "spawn_service", refused)
        assert launch.open_cmd() == 1
        err = capsys.readouterr().err
        assert "Traceback" not in err
        assert reason in err and f"({share})" in err, err
        assert err.rstrip().endswith(
            f"The service is not started. {advice}"), (reason, err)


def test_open_says_what_it_replaces_on_another_node(
        tmp_path, monkeypatch, capsys):
    # one service runs per user (the design): a start on this node
    # stops the one the record names on another node, so the terminal
    # says so before the service starts
    rec = _record()
    rec["hostname"] = "login99.cluster"
    service = _world(monkeypatch, tmp_path,
                     Service(record=rec, answers=False), static=tmp_path)
    assert launch.open_cmd() == 0
    assert len(service.starts) == 1
    out = capsys.readouterr().out
    note = (f"note: the record names a service on login99.cluster "
            f"(port {RUNNING_PORT}); one service runs per user, so that "
            "one stops when this one starts: point your browser and "
            "your tunnel at this node")
    assert note in out, out
    assert out.index(note) < out.index("starting askthedocs on")


def test_cross_node_record_never_probes_localhost_with_ign(
        tmp_path, monkeypatch, capsys):
    # a record naming another host must never trigger runtime.instance
    # (which sends the ign to localhost on this node), for stop, open,
    # _running, or _service_on_another_node
    rec = _record()
    rec["hostname"] = "login99.cluster"
    probed: list[dict] = []

    def spy_instance(record):
        probed.append(dict(record))
        if record.get("hostname") == "login99.cluster":
            # even if a stranger answered on this port, we never asked
            return {"service": "askthedocs"}
        return {"service": "askthedocs"}

    service = _world(monkeypatch, tmp_path,
                     Service(record=rec, answers=False), static=tmp_path)
    monkeypatch.setattr(launch.runtime, "instance", spy_instance)

    assert launch._running() is None
    assert launch._service_on_another_node() == rec
    assert probed == [], probed

    assert launch.stop_cmd() == 0
    stop_out = capsys.readouterr().out.strip()
    assert "the recorded service runs on login99.cluster" in stop_out
    assert probed == [], probed

    assert launch.open_cmd() == 0
    open_out = capsys.readouterr().out
    assert "note: the record names a service on login99.cluster" in open_out
    assert len(service.starts) == 1
    assert not any(r.get("hostname") == "login99.cluster" for r in probed), probed


def test_open_says_nothing_of_another_node_for_a_record_of_this_node(
        tmp_path, monkeypatch, capsys):
    # a record that names no other host (this node's own, or one the
    # service wrote before the host was recorded) starts here in silence
    service = _world(monkeypatch, tmp_path,
                     Service(record=_record(), answers=False), static=tmp_path)
    assert launch.open_cmd() == 0
    assert len(service.starts) == 1
    assert "the record names a service on" not in capsys.readouterr().out


def test_open_names_the_pip_of_this_install_for_the_web_extra(
        tmp_path, monkeypatch, capsys):
    import sys
    from askthedocs import floor
    # no checkout answers the floor: the pip beside the interpreter in
    # use, by its full path (a command that exists, whatever the
    # environment is named)
    monkeypatch.setattr(launch, "_web_stack_present", lambda: False)
    monkeypatch.setattr(floor, "discover",
                        lambda *a, **k: (_ for _ in ()).throw(
                            floor.FloorError("no checkout")))
    assert launch.open_cmd() == 1
    err = capsys.readouterr().err
    pip = Path(sys.executable).with_name("pip")
    assert (f"Install with {pip} install 'tools/askthedocs[web]' from "
            "the clone root") in err, err
    # the clone's own environment (the interpreter inside the checkout
    # the floor finds): the README's spelling, as before
    checkout = tmp_path / "SOLPS-ITER"
    monkeypatch.setattr(sys, "executable",
                        str(checkout / ".venv" / "bin" / "python"))
    monkeypatch.setattr(floor, "discover",
                        lambda *a, **k: (tmp_path, checkout, "a rung"))
    assert launch.open_cmd() == 1
    err = capsys.readouterr().err
    assert ("Install with .venv/bin/pip install 'tools/askthedocs[web]' "
            "from the clone root") in err, err


def test_open_browser_skips_xdg_open_on_headless_linux(monkeypatch):
    monkeypatch.setattr(launch.sys, "platform", "linux")
    monkeypatch.setattr(launch.os, "name", "posix")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.delenv("BROWSER", raising=False)

    def must_not_run(*args, **kwargs):
        raise AssertionError("xdg-open must not run on headless Linux")

    monkeypatch.setattr(launch.subprocess, "run", must_not_run)
    assert launch.open_browser("http://127.0.0.1:18400/?ign=abc") is False


def test_open_browser_linux_passes_devnull_stdin_and_timeout(monkeypatch):
    monkeypatch.setattr(launch.sys, "platform", "linux")
    monkeypatch.setattr(launch.os, "name", "posix")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("BROWSER", raising=False)
    seen = []

    class OK:
        returncode = 0

    def spy_run(cmd, **kwargs):
        seen.append((cmd, kwargs))
        return OK()

    monkeypatch.setattr(launch.subprocess, "run", spy_run)
    assert launch.open_browser("http://127.0.0.1:18400/") is True
    assert seen[0][0][0] == "xdg-open"
    assert seen[0][1].get("stdin") is launch.subprocess.DEVNULL
    assert seen[0][1].get("timeout") == 15

    def timed_out(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, 15)

    monkeypatch.setattr(launch.subprocess, "run", timed_out)
    assert launch.open_browser("http://127.0.0.1:18400/") is False


# ------------------------------------------------------- the command line

def test_the_command_line_wires_stop_and_the_idle_time(tmp_path,
                                                       monkeypatch,
                                                       capsys):
    # nothing runs (the home folder of this test holds no record), so
    # the real command says so
    monkeypatch.setattr(sys, "argv", ["askthedocs"])
    assert cli.main(["stop"]) == 0
    assert capsys.readouterr().out.strip() == "nothing to stop"
    assert cli.main(["open", "--idle-timeout", "-1"]) == 1
    assert "must be 0 or more" in capsys.readouterr().err


# ------------------------------------------------------------- the icon

#: where a launcher writes the line of a click that could not start
LAUNCHER_LOG = ".local/share/askthedocs/launcher.log"

#: the script the macOS bundle and the Linux entry run
SCRIPT = "askthedocs-open"

#: the tests that run a launcher body need a shell
needs_shell = pytest.mark.skipif(os.name == "nt",
                                 reason="the launcher bodies are shell "
                                 "scripts")


def _icon_home(tmp_path, monkeypatch) -> Path:
    """A private home folder for the launcher writers; it exists."""
    home = tmp_path / "icon-home"
    home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    return home


def _stand_in(bin_dir: Path, name: str, record: Path) -> None:
    """A stand-in for osascript or for a desktop notifier: it writes
    its name and its arguments to *record* and shows nothing."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    path = bin_dir / name
    path.write_text(f'#!/bin/sh\necho "{name} $*" >> "{record}"\n',
                    encoding="utf-8")
    path.chmod(0o755)


def _only_tools(folder: Path, *names: str) -> Path:
    """A folder for the PATH that holds the named system programs and
    nothing else (links to the real ones): no notifier of the
    machine can be reached through it."""
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        (folder / name).symlink_to(shutil.which(name))
    return folder


def _click(script: Path, home: Path, path: Path, cwd: Path):
    """Run a launcher body the way a click does: from another folder,
    with a private HOME and a PATH of the test's choosing."""
    return subprocess.run(
        [shutil.which("sh"), str(script)], cwd=cwd, timeout=60,
        env={"HOME": str(home), "PATH": str(path)}, check=False,
        capture_output=True, text=True)


def _one_log_line(home: Path, program: Path) -> None:
    """launcher.log holds one line: a time stamp, then the path of
    the missing program."""
    lines = (home / LAUNCHER_LOG).read_text(
        encoding="utf-8").splitlines()
    assert len(lines) == 1
    assert re.match(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} ", lines[0])
    assert lines[0].endswith(f"its program is missing: {program}")


@needs_shell
def test_the_macos_icon_says_so_when_its_program_is_gone(tmp_path,
                                                          monkeypatch):
    # the install was moved or deleted: a click names the missing
    # program and the remedy in a dialog (a stand-in answers for
    # osascript, first on the PATH), writes one line to launcher.log,
    # and exits with 1
    from askthedocs import shortcut
    home = _icon_home(tmp_path, monkeypatch)
    program = tmp_path / "gone" / "bin" / "askthedocs"
    app = shortcut.install_darwin(program)
    script = app / "Contents" / "MacOS" / SCRIPT
    record = tmp_path / "calls.txt"
    _stand_in(tmp_path / "bin", "osascript", record)
    tools = _only_tools(tmp_path / "tools", "mkdir", "date")
    run = _click(script, home, f'{tmp_path / "bin"}:{tools}', tmp_path)
    assert run.returncode == 1, run.stderr
    assert run.stdout == "" and run.stderr == ""
    calls = record.read_text(encoding="utf-8")
    assert calls.startswith("osascript ")
    assert str(program) in calls
    assert shortcut.REMEDY in calls
    _one_log_line(home, program)


@needs_shell
def test_the_macos_and_linux_launchers_share_one_body(tmp_path,
                                                       monkeypatch):
    # one body for both: the two launchers differ in one block only,
    # the one that shows the message (a dialog, or a notifier)
    from askthedocs import shortcut
    home = _icon_home(tmp_path, monkeypatch)
    program = tmp_path / "bin" / "askthedocs"
    macos = (shortcut.install_darwin(program) / "Contents" / "MacOS"
             / SCRIPT).read_text(encoding="utf-8")
    shortcut.install_linux(program)
    linux = (home / ".local" / "share" / "applications"
             / SCRIPT).read_text(encoding="utf-8")

    def parts(text: str) -> tuple[str, str, str]:
        """What stands before the block that shows the message, that
        block, and what stands after it."""
        head, rest = text.split('>> "$log"\n')
        shown, tail = rest.split("    exit 1\n")
        return head, shown, tail

    head_macos, shown_macos, tail_macos = parts(macos)
    head_linux, shown_linux, tail_linux = parts(linux)
    assert head_macos == head_linux
    assert tail_macos == tail_linux
    assert "osascript" in shown_macos and "notifier" not in shown_macos
    assert "notifier" in shown_linux and "osascript" not in shown_linux


@needs_shell
@pytest.mark.parametrize("present, asked", [
    (("zenity", "kdialog", "notify-send"), "zenity"),
    (("kdialog", "notify-send"), "kdialog"),
])
def test_the_linux_icon_says_so_through_the_first_notifier_it_finds(
        tmp_path, monkeypatch, present, asked):
    # the order is fixed (zenity, kdialog, xmessage, notify-send): of
    # the stand-ins on the PATH only the first is asked, and the log
    # line is written as on macOS. --remove takes the entry out with
    # the script beside it
    from askthedocs import shortcut
    home = _icon_home(tmp_path, monkeypatch)
    program = tmp_path / "gone" / "bin" / "askthedocs"
    desktop = shortcut.install_linux(program)
    script = desktop.parent / SCRIPT
    assert f'Exec=sh "{script}"' in desktop.read_text(encoding="utf-8")
    record = tmp_path / "calls.txt"
    for name in present:
        _stand_in(tmp_path / "bin", name, record)
    tools = _only_tools(tmp_path / "tools", "mkdir", "date")
    run = _click(script, home, f'{tmp_path / "bin"}:{tools}', tmp_path)
    assert run.returncode == 1, run.stderr
    assert run.stdout == "" and run.stderr == ""
    calls = record.read_text(encoding="utf-8")
    assert calls.startswith(asked + " ")
    for name in ("zenity", "kdialog", "xmessage", "notify-send"):
        if name != asked:
            assert name not in calls
    assert str(program) in calls
    assert shortcut.REMEDY in calls
    _one_log_line(home, program)
    assert shortcut.remove_linux() == desktop
    assert not desktop.exists() and not script.exists()


@needs_shell
def test_the_linux_icon_still_logs_when_no_notifier_is_there(
        tmp_path, monkeypatch):
    # a machine without any of the four notifiers: nothing can be
    # shown, and the line in launcher.log is still written
    from askthedocs import shortcut
    home = _icon_home(tmp_path, monkeypatch)
    program = tmp_path / "gone" / "bin" / "askthedocs"
    script = shortcut.install_linux(program).parent / SCRIPT
    tools = _only_tools(tmp_path / "tools", "mkdir", "date")
    run = _click(script, home, tools, tmp_path)
    assert run.returncode == 1, run.stderr
    assert run.stdout == "" and run.stderr == ""
    _one_log_line(home, program)


@needs_shell
@pytest.mark.parametrize("writer", ["install_darwin", "install_linux"])
def test_a_gone_folder_sends_the_icon_on_from_the_home_folder(
        tmp_path, monkeypatch, writer):
    # the folder the icon was made in no longer exists: the program
    # still starts, from the home folder, and the click is not one
    # that could not start
    from askthedocs import shortcut
    home = _icon_home(tmp_path, monkeypatch)
    program = tmp_path / "bin" / "askthedocs"
    program.parent.mkdir()
    program.write_text("#!/bin/sh\npwd\n", encoding="utf-8")
    program.chmod(0o755)
    launch_dir = tmp_path / "clone"
    launch_dir.mkdir()
    monkeypatch.chdir(launch_dir)
    written = getattr(shortcut, writer)(program)
    monkeypatch.chdir(tmp_path)
    shutil.rmtree(launch_dir)
    if writer == "install_linux":
        script = written.parent / SCRIPT
    else:
        script = written / "Contents" / "MacOS" / SCRIPT
    run = _click(script, home, _only_tools(tmp_path / "tools"), tmp_path)
    assert run.returncode == 0, run.stderr
    assert Path(run.stdout.strip()).resolve() == home.resolve()
    assert not (home / LAUNCHER_LOG).exists()


def test_a_launcher_carries_a_named_database_and_client_only(
        tmp_path, monkeypatch):
    # the icon follows the records like every face: a moved index
    # home and a corpus root reach it without the icon being made
    # again, so neither is written into it, however each was given
    # (--home or the variable; the checkout setting). A database file
    # named directly and a web client folder are carried when they
    # are set, and nothing is when they are not. os.environ is read,
    # never mutated
    from askthedocs import floor, locate, shortcut
    home = _icon_home(tmp_path, monkeypatch)
    monkeypatch.delenv("ASKTHEDOCS_STATIC", raising=False)
    program = tmp_path / "bin" / "askthedocs"
    macos = (home / "Applications" / "Askthedocs.app" / "Contents"
             / "MacOS" / SCRIPT)
    linux = home / ".local" / "share" / "applications" / SCRIPT

    def carried() -> list[str]:
        """The two shell bodies and the Windows body, as written now."""
        shortcut.install_darwin(program)
        shortcut.install_linux(program)
        return ([path.read_text(encoding="utf-8")
                 for path in (macos, linux)]
                + [shortcut._cmd_body(program)])

    locate.set_index_home(tmp_path / "scratch" / "atd")
    monkeypatch.setenv(locate.HOME_ENV, str(tmp_path / "exported-home"))
    monkeypatch.setenv(floor.REPOS_ENV, str(tmp_path / "repos"))
    assert shortcut._baked_values() == {}
    assert shortcut._env_lines("sh") == ""
    assert shortcut._env_lines("cmd") == ""
    for text in carried():
        assert "export " not in text and "ASKTHEDOCS_" not in text
    named, client = str(tmp_path / "named.db"), str(tmp_path / "client")
    monkeypatch.setenv("ASKTHEDOCS_DB", named)
    monkeypatch.setenv("ASKTHEDOCS_STATIC", client)
    assert shortcut._baked_values() == {"ASKTHEDOCS_DB": named,
                                        "ASKTHEDOCS_STATIC": client}
    texts = carried()
    for text in texts[:2]:
        assert f"export ASKTHEDOCS_DB='{named}'" in text
        assert f"export ASKTHEDOCS_STATIC='{client}'" in text
        assert text.count("export ") == 2
    assert f'set "ASKTHEDOCS_DB={named}"' in texts[2]
    assert f'set "ASKTHEDOCS_STATIC={client}"' in texts[2]
    assert texts[2].count("ASKTHEDOCS_") == 2
    for text in texts:
        # the index home and the corpus root are not there, by name
        # or by the paths this test gave them
        assert locate.HOME_ENV not in text
        assert floor.REPOS_ENV not in text
        for given in ("atd", "exported-home", "repos"):
            assert given not in text
    assert locate.index_home_redirected()
    assert os.environ[locate.HOME_ENV] == str(tmp_path / "exported-home")


def test_a_second_install_is_named_when_it_replaces_the_first(
        tmp_path, monkeypatch, capsys):
    # one launcher per user: the command reads the program path of
    # the launcher it finds and prints one line naming it when it is
    # another install's; the same path again prints no such line
    from askthedocs import shortcut
    home = _icon_home(tmp_path, monkeypatch)
    monkeypatch.setattr(sys, "platform", "darwin")
    first, second = (tmp_path / "one" / "askthedocs",
                     tmp_path / "two" / "askthedocs")
    app = home / "Applications" / "Askthedocs.app"
    monkeypatch.setattr(shortcut, "_cli_path", lambda: first)
    assert cli.main(["shortcut"]) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[0] == f"installed: {app}"
    assert "pointed at" not in out
    assert cli.main(["shortcut"]) == 0
    assert "pointed at" not in capsys.readouterr().out
    monkeypatch.setattr(shortcut, "_cli_path", lambda: second)
    assert cli.main(["shortcut"]) == 0
    assert capsys.readouterr().out.splitlines()[:2] == [
        f"note: this launcher replaces one that pointed at {first}",
        f"installed: {app}"]
    assert shortcut.pointed_at() == str(second)


def test_remove_says_which_program_the_icon_pointed_at(
        tmp_path, monkeypatch, capsys):
    # --remove names the program the launcher pointed at; with no
    # launcher on the machine it names none
    from askthedocs import shortcut
    home = _icon_home(tmp_path, monkeypatch)
    monkeypatch.setattr(sys, "platform", "darwin")
    program = tmp_path / "one" / "askthedocs"
    app = home / "Applications" / "Askthedocs.app"
    monkeypatch.setattr(shortcut, "_cli_path", lambda: program)
    assert cli.main(["shortcut"]) == 0
    capsys.readouterr()
    assert cli.main(["shortcut", "--remove"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        f"removed: {app}", f"  it pointed at {program}"]
    assert not app.exists()
    assert shortcut.pointed_at() is None
    assert cli.main(["shortcut", "--remove"]) == 0
    assert capsys.readouterr().out.splitlines() == [f"removed: {app}"]


def test_the_windows_body_guards_its_program_and_its_folder(
        tmp_path, monkeypatch):
    # pinned by its text, since it cannot run here: the program is
    # checked first, and a missing one is said in console lines that
    # wait for a key, before the exit with code 1; the folder of the
    # install is entered when it exists, and the home folder is taken
    # otherwise
    from askthedocs import shortcut
    _icon_home(tmp_path, monkeypatch)
    monkeypatch.setattr(shortcut, "_make_lnk", lambda *args: None)
    launch_dir = tmp_path / "clone"
    launch_dir.mkdir()
    monkeypatch.chdir(launch_dir)
    program = Path("C:/venv/Scripts/askthedocs.exe")
    assert shortcut.install_windows(program).name == "Askthedocs.lnk"
    # read as bytes: the text mode would fold the line ends of cmd
    body = (Path.home() / "AppData" / "Local" / "askthedocs"
            / "askthedocs-launch.cmd").read_bytes().decode("utf-8")
    assert "\n" not in body.replace("\r\n", "")    # every line ends CRLF
    lines = body.split("\r\n")
    assert lines[:3] == ["@echo off", f'set "program={program}"',
                         'if exist "%program%" goto run']
    assert lines[3:8] == [f"echo {shortcut.GONE}",
                          'echo     "%program%"',
                          f"echo {shortcut.REMEDY}", "pause", "exit /b 1"]
    assert lines[8:11] == [":run", f'cd /d "{launch_dir.resolve()}" 2>nul',
                           'if errorlevel 1 cd /d "%USERPROFILE%"']
    assert lines[-2:] == ['"%program%" open', ""]
    assert "ASKTHEDOCS" not in body


def test_the_windows_shortcut_starts_in_the_home_folder(tmp_path,
                                                        monkeypatch):
    # the shortcut asks Windows to start in the home folder, which is
    # always there; changing folder is the body's step, with its
    # guard, so a folder of the install that is gone stops nothing
    from askthedocs import shortcut
    home = _icon_home(tmp_path, monkeypatch)
    launch_dir = tmp_path / "clone"
    launch_dir.mkdir()
    monkeypatch.chdir(launch_dir)
    given: list[tuple] = []
    monkeypatch.setattr(shortcut, "_make_lnk",
                        lambda *args: given.append(args))
    shortcut_path = shortcut.install_windows(tmp_path / "askthedocs.exe")
    assert shortcut_path.name == "Askthedocs.lnk"
    assert len(given) == 1
    target, start_in = given[0][1], given[0][2]
    assert start_in == home
    body = target.read_bytes()
    assert target.name == "askthedocs-launch.cmd"
    assert f'cd /d "{launch_dir.resolve()}" 2>nul'.encode() in body
    assert b'if errorlevel 1 cd /d "%USERPROFILE%"' in body
    assert b"\r\r\n" not in body
    assert b"\r\n" in body

    # _cli_path accepts askthedocs.exe when running on Windows
    exe = tmp_path / "askthedocs.exe"
    exe.write_text("", encoding="utf-8")
    monkeypatch.setattr(shortcut.sys, "platform", "win32")
    monkeypatch.setattr(shortcut.sys, "argv", [str(exe), "shortcut"])
    assert shortcut._cli_path() == exe.resolve()


def test_open_browser_uses_private_redirect_file_not_ign_in_argv(
        tmp_path, monkeypatch):
    """On POSIX, open_browser hands a 0600 file:// redirect to the opener
    so the ign never appears on the opener's command line, and leaves
    the file on disk so an async browser can read it after the opener
    returns."""
    from urllib.parse import urlparse
    from urllib.request import url2pathname

    secret = "cd" * 32
    url = f"http://127.0.0.1:18400/?ign={secret}"
    seen: list[tuple[list[str], int, str]] = []

    class OK:
        returncode = 0

    def spy_run(cmd, **kwargs):
        target = cmd[1]
        assert secret not in target
        assert target.startswith("file://")
        p = Path(url2pathname(urlparse(target).path))
        mode = stat.S_IMODE(p.stat().st_mode)
        content = p.read_text(encoding="utf-8")
        seen.append((cmd, mode, content))
        return OK()

    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("BROWSER", raising=False)
    monkeypatch.setattr(launch.subprocess, "run", spy_run)
    assert launch.open_browser(url) is True
    assert len(seen) == 1
    cmd, mode, content = seen[0]
    assert mode == 0o600
    assert url in content
    p = Path(url2pathname(urlparse(cmd[1]).path))
    assert p.is_file()


def test_open_browser_redirect_survives_async_opener_and_sweeps_stale(
        tmp_path, monkeypatch):
    """A fast-returning opener hands off to a browser that reads the
    redirect file 300 ms later; stale files from earlier starts are swept
    while the current start's file stays, and a failed opener removes its
    own file."""
    import time

    share = locate.user_share()
    share.mkdir(parents=True, exist_ok=True)
    stale = share / "open-earlier_start.html"
    stale.write_text("old", encoding="utf-8")
    rec = _record(28955)
    rec["start_tag"] = "current_start"
    launch.runtime.write_record(launch.runtime.record_path(), rec)

    # Stand-in opener on PATH that exits 0 at once and spawns a child
    # that reads the file 300 ms later.
    result_file = tmp_path / "slow-read.txt"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    opener_name = "open" if sys.platform == "darwin" else "xdg-open"
    opener = bin_dir / opener_name
    opener.write_text(
        f"#!{sys.executable}\n"
        "import subprocess, sys\n"
        f"out = {str(result_file)!r}\n"
        "target = sys.argv[1]\n"
        "code = (\n"
        "  'import time, pathlib, urllib.parse, urllib.request; '\n"
        "  'time.sleep(0.3); '\n"
        "  'p = pathlib.Path(urllib.request.url2pathname('\n"
        "  'urllib.parse.urlparse(%r).path)); '\n"
        "  'pathlib.Path(%r).write_text('\n"
        "  'p.read_text(encoding=\"utf-8\") if p.is_file() else \"GONE\", '\n"
        "  'encoding=\"utf-8\")'\n"
        ") % (target, out)\n"
        "subprocess.Popen([sys.executable, '-c', code], start_new_session=True)\n"
        "sys.exit(0)\n",
        encoding="utf-8",
    )
    opener.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("BROWSER", raising=False)

    url = launch.runtime.ign_url(rec)
    assert launch.open_browser(url) is True
    assert not stale.exists()
    current = share / "open-current_start.html"
    assert current.is_file()
    deadline = time.monotonic() + 5.0
    while not result_file.is_file() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert result_file.is_file()
    assert url in result_file.read_text(encoding="utf-8")

    # A second open for the same start keeps the current file intact.
    assert launch.open_browser(url) is True
    assert current.is_file()

    # A failed opener unlinks its redirect file so nothing unused remains.
    class Fail:
        returncode = 1

    monkeypatch.setattr(launch.subprocess, "run", lambda *a, **k: Fail())
    assert launch.open_browser(url) is False
    assert not current.exists()


def test_open_browser_linux_honors_browser_env_detached_and_percent_s(
        tmp_path, monkeypatch):
    """On Linux, $BROWSER (colon-separated, with optional %s) runs
    detached via Popen instead of xdg-open, and does not wait for exit."""
    import time

    monkeypatch.setattr(launch.sys, "platform", "linux")
    monkeypatch.setattr(launch.os, "name", "posix")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)

    def must_not_run(*args, **kwargs):
        raise AssertionError("xdg-open must not run when $BROWSER is set")

    monkeypatch.setattr(launch.subprocess, "run", must_not_run)

    # Stand-in firefox that records its argument and stays alive briefly
    # to prove open_browser does not block waiting for it.
    arg_log = tmp_path / "firefox-args.txt"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    ff = bin_dir / "firefox"
    ff.write_text(
        f"#!{sys.executable}\n"
        "import pathlib, sys, time\n"
        f"pathlib.Path({str(arg_log)!r}).write_text(' '.join(sys.argv[1:]), encoding='utf-8')\n"
        "time.sleep(0.5)\n",
        encoding="utf-8",
    )
    ff.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")

    url = "http://127.0.0.1:28955/?ign=" + "ef" * 32
    for spec in ("firefox:%s", "firefox --new-tab %s",
                 "no-such-browser-bin:firefox %s"):
        arg_log.unlink(missing_ok=True)
        monkeypatch.setenv("BROWSER", spec)
        t0 = time.monotonic()
        assert launch.open_browser(url) is True, spec
        elapsed = time.monotonic() - t0
        assert elapsed < 0.45, f"open_browser waited on $BROWSER ({spec})"
        deadline = time.monotonic() + 5.0
        while not arg_log.is_file() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert arg_log.is_file(), spec
        recorded = arg_log.read_text(encoding="utf-8")
        assert recorded.endswith(".html") and "file://" in recorded
        assert "%s" not in recorded
        assert ("ef" * 32) not in recorded


def test_open_browser_windows_uses_private_redirect_file(monkeypatch):
    """On Windows, os.startfile receives the local redirect file path
    rather than the raw URL carrying the ign."""
    secret = "ab" * 32
    url = f"http://127.0.0.1:28955/?ign={secret}"
    seen: list[str] = []

    monkeypatch.setattr(launch.sys, "platform", "win32")
    monkeypatch.setattr(launch.os, "startfile",
                        lambda target: seen.append(target), raising=False)
    assert launch.open_browser(url) is True
    assert len(seen) == 1
    assert secret not in seen[0]
    p = Path(seen[0])
    assert p.is_file()
    assert url in p.read_text(encoding="utf-8")

    # Failure cleans up the redirect file.
    def boom(target):
        seen.append(target)
        raise OSError("no handler")

    monkeypatch.setattr(launch.os, "startfile", boom, raising=False)
    assert launch.open_browser(url) is False
    assert not Path(seen[-1]).exists()


def test_open_over_ssh_skips_browser_and_prints_forward_and_url(
        tmp_path, monkeypatch, capsys):
    """With SSH_CONNECTION or SSH_TTY set and no --browser, open skips
    launching a browser and prints both the ssh -N -L command and the
    ign address. --browser overrides; --no-browser skips locally too."""
    service = _world(monkeypatch, tmp_path, Service(record=_record(18405)),
                     static=tmp_path)
    monkeypatch.setenv("SSH_CONNECTION", "10.0.0.1 12345 10.0.0.2 22")
    assert launch.open_cmd() == 0
    assert service.opened == []
    out = capsys.readouterr().out
    assert "SSH session detected" in out
    assert "1. In a terminal on YOUR local machine" in out
    assert "ssh -N -L 18405:127.0.0.1:18405 " in out
    assert "2. In a web browser on YOUR local machine" in out
    assert _ign_address(18405) in out
    assert "askthedocs open --browser" in out
    assert "env BROWSER=firefox" in out

    # --browser forces browser launch even over SSH
    assert launch.open_cmd(browser=True) == 0
    assert service.opened == [_ign_address(18405)]
    capsys.readouterr()

    # --no-browser skips browser locally too
    monkeypatch.delenv("SSH_CONNECTION", raising=False)
    service.opened.clear()
    assert cli.main(["open", "--no-browser"]) == 0
    assert service.opened == []
    out2 = capsys.readouterr().out
    assert "ssh -N -L 18405:127.0.0.1:18405 " in out2
    assert _ign_address(18405) in out2


def test_open_browser_linux_failing_browser_returns_false_and_cleans_redirect(
        tmp_path, monkeypatch):
    """On headless Linux (no DISPLAY/WAYLAND_DISPLAY, no SSH vars), a
    $BROWSER command that exits non-zero right away returns False, leaves
    no redirect file on disk, and falls through to the next entry if one
    succeeds."""
    from askthedocs import locate

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.delenv(locate.HOME_ENV, raising=False)
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.delenv("SSH_CONNECTION", raising=False)
    monkeypatch.delenv("SSH_TTY", raising=False)
    monkeypatch.setattr(launch.sys, "platform", "linux")
    monkeypatch.setattr(launch.os, "name", "posix")
    locate.set_index_home(home / ".local" / "share" / "askthedocs")

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    good = bin_dir / "good-browser"
    good.write_text("#!/bin/sh\nsleep 0.5\n", encoding="utf-8")
    good.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")

    bad_cmd = shutil.which("false") or "/bin/sh -c 'exit 1'"
    url = "http://127.0.0.1:28961/?ign=" + "ab" * 32
    runtime_dir = locate.index_home()

    # 1. Failing command alone: returns False and deletes the redirect file.
    monkeypatch.setenv("BROWSER", bad_cmd)
    try:
        assert launch.open_browser(url) is False
        leftover = list(runtime_dir.glob("open-*.html"))
        assert leftover == []

        # 2. Failing command followed by a working one: advances and succeeds.
        monkeypatch.setenv("BROWSER", f"{bad_cmd}:{good} %s")
        assert launch.open_browser(url) is True
        leftover_good = list(runtime_dir.glob("open-*.html"))
        assert len(leftover_good) == 1
    finally:
        locate.set_index_home(None)
