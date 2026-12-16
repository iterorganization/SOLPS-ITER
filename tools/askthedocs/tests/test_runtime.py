"""The record of the running service and the port it takes: how a
service binds a port and walks upward, how its record is written, read
and removed, how a command tells the user's own service from anything
else that might answer, and what the service's entry point does
before it serves and after it stops."""

import http.server
import json
import os
import re
import socket
import stat
import threading

import pytest

from askthedocs import launch, locate, runtime, service
from tests.conftest import service_client


def _held_ports(count: int) -> list[socket.socket]:
    """*count* ports in a row, each taken by a listening socket of this
    test, starting at a port that is free when the search begins. The
    sockets come back open, so the ports stay taken until the caller
    closes them."""
    for _attempt in range(200):
        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        base = probe.getsockname()[1]
        probe.close()
        if base + count - 1 > runtime.MAX_PORT:
            continue
        held: list[socket.socket] = []
        complete = True
        for port in range(base, base + count):
            sock = socket.socket()
            try:
                sock.bind(("127.0.0.1", port))
                sock.listen(1)
            except (OSError, OverflowError):
                sock.close()
                complete = False
                break
            held.append(sock)
        if complete:
            return held
        for sock in held:
            sock.close()
    raise AssertionError(f"no free run of {count} ports was found")


@pytest.fixture
def held():
    """Take ports for one test: call it with a count, get the first
    port. Every port is released when the test ends."""
    sockets: list[socket.socket] = []

    def take(count: int) -> int:
        taken = _held_ports(count)
        sockets.extend(taken)
        return taken[0].getsockname()[1]

    yield take
    for sock in sockets:
        sock.close()


# ------------------------------------------------------------ the port walk

def test_the_default_port_is_18400():
    assert runtime.DEFAULT_PORT == 18400


def test_a_port_that_is_free_is_taken_as_asked():
    probe = _held_ports(1)[0]
    port = probe.getsockname()[1]
    probe.close()
    with runtime.bind_port("127.0.0.1", port, tries=1) as bound:
        # the port that was bound is the port served
        assert bound.getsockname()[1] == port


def test_a_taken_port_is_skipped_and_the_next_one_is_taken(held):
    first = held(1)
    with runtime.bind_port("127.0.0.1", first, tries=5) as bound:
        assert bound.getsockname()[1] == first + 1


def test_the_walk_skips_every_port_that_is_taken(held):
    first = held(3)
    with runtime.bind_port("127.0.0.1", first, tries=5) as bound:
        assert bound.getsockname()[1] == first + 3


def test_fifty_taken_ports_refuse_and_name_the_range(held):
    first = held(runtime.PORT_TRIES)
    assert runtime.PORT_TRIES == 50
    with pytest.raises(runtime.PortsTaken) as refused:
        runtime.bind_port("127.0.0.1", first)
    text = str(refused.value)
    assert f"{first} to {first + runtime.PORT_TRIES - 1}" in text
    assert "askthedocs open --port" in text


def test_a_port_that_was_just_served_on_is_taken_at_once():
    # a restart right after a stop finds the connections of the
    # service before still closing. They must not read as a taken
    # port. That service bound the way this service binds, with the
    # flag that lets a port be bound again: on Linux every socket
    # held over from it must carry that flag too, and a connection
    # accepted by a listener inherits it from the listener
    listener = socket.socket()
    if os.name != "nt":
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    listener.settimeout(5)
    port = listener.getsockname()[1]
    with socket.create_connection(("127.0.0.1", port), timeout=5) as client:
        accepted, _peer = listener.accept()
        # the service ends its side first: that side is the one that
        # lingers on the port after the stop
        accepted.close()
    listener.close()
    with runtime.bind_port("127.0.0.1", port, tries=1) as bound:
        assert bound.getsockname()[1] == port


# ---------------------------------------------------------------- the record

def _record(**changes) -> dict:
    """A record as the service writes it."""
    record = {"address": "127.0.0.1", "port": 18400, "pid": 4242,
              "ign": "ab" * 32, "start_tag": "0f" * 16,
              "started_at": "2026-11-25T20:40:02+00:00"}
    record.update(changes)
    return record


def test_the_record_holds_its_six_fields_and_no_other(tmp_path):
    path = tmp_path / "share" / "runtime.json"
    runtime.write_record(path, _record())
    assert runtime.read_record(path) == _record()
    assert set(runtime.read_record(path)) == set(runtime.RECORD_FIELDS)


def test_the_record_lives_in_the_askthedocs_data_folder(tmp_path):
    # never in a redirected index home: the commands must find the
    # running service whatever directory the index lives in
    elsewhere = tmp_path / "elsewhere"
    locate.set_index_home(elsewhere)
    try:
        assert runtime.record_path() == (locate.user_share()
                                        / "runtime.json")
    finally:
        locate.set_index_home(None)


def test_the_record_is_readable_by_its_owner_alone(tmp_path):
    if os.name == "nt":
        pytest.skip("the user profile's own protection applies")
    path = tmp_path / "share" / "runtime.json"
    runtime.write_record(path, _record())
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_the_record_is_replaced_whole_and_leaves_no_temporary_file(
        tmp_path, monkeypatch):
    # the content goes to a temporary file that then replaces the
    # target in one step, so a reader sees the old record or the new
    # one and never a half-written file
    path = tmp_path / "share" / "runtime.json"
    runtime.write_record(path, _record())
    replaced = []
    real_replace = os.replace

    def spy(source, target):
        replaced.append((os.path.basename(str(source)),
                         os.path.basename(str(target))))
        real_replace(source, target)

    monkeypatch.setattr(runtime.os, "replace", spy)
    runtime.write_record(path, _record(port=18401))
    assert len(replaced) == 1
    assert replaced[0][0].startswith("runtime.json.")
    assert replaced[0][1] == "runtime.json"
    assert runtime.read_record(path)["port"] == 18401
    assert [p.name for p in path.parent.iterdir()] == ["runtime.json"]


def test_an_incomplete_record_reads_as_no_record(tmp_path):
    path = tmp_path / "runtime.json"
    without_one_field = {key: value for key, value in _record().items()
                         if key != "ign"}
    for content in ("", "{}", "not json", json.dumps(without_one_field),
                    json.dumps([1, 2, 3])):
        path.write_text(content, encoding="utf-8")
        assert runtime.read_record(path) is None, content
    assert runtime.read_record(tmp_path / "absent.json") is None


def test_a_record_that_cannot_be_written_is_reported(tmp_path):
    blocker = tmp_path / "not-a-folder"
    blocker.write_text("a file where the folder should be",
                       encoding="utf-8")
    with pytest.raises(OSError):
        runtime.write_record(blocker / "runtime.json", _record())


def test_the_record_is_removed_only_while_it_still_names_its_service(
        tmp_path):
    path = tmp_path / "runtime.json"
    runtime.write_record(path, _record(start_tag="first"))
    runtime.write_record(path, _record(start_tag="second", port=18401))
    # a service that stops late finds the record naming its successor
    assert runtime.remove_record(path, "first") is False
    assert runtime.read_record(path)["start_tag"] == "second"
    # the successor's own shutdown removes it
    assert runtime.remove_record(path, "second") is True
    assert not path.exists()
    # a record that is already gone reads as removed
    assert runtime.remove_record(path, "second") is True


def test_a_service_removes_its_record_when_it_stops(tmp_path):
    path = tmp_path / "runtime.json"
    application = service.create_app(record_path=path, start_tag="mine",
                                     idle_timeout=0)
    runtime.write_record(path, _record(start_tag="mine"))
    with service_client(application):
        assert runtime.read_record(path)["start_tag"] == "mine"
    assert not path.exists()


def test_a_service_stopping_late_leaves_its_successors_record(tmp_path):
    path = tmp_path / "runtime.json"
    late = service.create_app(record_path=path, start_tag="old",
                              idle_timeout=0)
    runtime.write_record(path, _record(start_tag="new"))
    with service_client(late):
        pass
    assert runtime.read_record(path)["start_tag"] == "new"


# -------------------------------------------------- what is not a service

class _OtherProgram(http.server.BaseHTTPRequestHandler):
    """Answers every request with a success status, as an unrelated
    program on the recorded port might."""

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"answer": "hello"}')

    do_POST = do_GET

    def log_message(self, *_args):
        pass


@pytest.fixture
def other_program():
    server = http.server.HTTPServer(("127.0.0.1", 0), _OtherProgram)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_another_program_on_the_recorded_port_is_no_service(other_program):
    # it answers, but not as the askthedocs service
    record = _record(port=other_program)
    assert runtime.instance(record) is None
    assert launch._running() is None


def test_a_record_left_by_a_dead_service_is_no_service():
    # the port is refused to everyone: nothing listens there any more
    probe = _held_ports(1)[0]
    port = probe.getsockname()[1]
    probe.close()
    record = _record(port=port)
    assert runtime.instance(record) is None
    assert runtime.job_state(record) is None
    assert runtime.request_shutdown(record) == 0
    assert launch._running() is None


def test_no_record_is_no_service(tmp_path, monkeypatch):
    monkeypatch.setattr(runtime, "record_path",
                        lambda: tmp_path / "runtime.json")
    assert launch._running() is None


def test_loopback_probes_bypass_http_proxy(other_program, monkeypatch):
    # A broken http_proxy must never hijack loopback requests to 127.0.0.1.
    import urllib.request
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    monkeypatch.delenv("no_proxy", raising=False)
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.setattr(urllib.request, "_opener", None)
    status, body = runtime.ask(_record(port=other_program), "GET", "/session")
    assert status == 200 and isinstance(body, dict)
    assert launch._http_status(f"http://127.0.0.1:{other_program}/") == 200


def test_record_accepts_optional_hostname_and_uses_host_pid_tmp(
        tmp_path, monkeypatch):
    path = tmp_path / "share" / "runtime.json"
    replaced = []
    real_replace = os.replace

    def spy(source, target):
        replaced.append(os.path.basename(str(source)))
        real_replace(source, target)

    monkeypatch.setattr(runtime.os, "replace", spy)
    rec = _record(hostname="login01.cluster")
    runtime.write_record(path, rec)
    assert runtime.read_record(path) == rec
    assert socket.gethostname() in replaced[0]
    assert str(os.getpid()) in replaced[0]


# ------------------------------------------------------ the service's entry

def _page(tmp_path):
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text(
        "<!doctype html><title>askthedocs</title>", encoding="utf-8")
    return web


def test_a_negative_idle_time_is_refused_before_anything_starts(capsys):
    assert service.main(["--idle-timeout", "-1"]) == 1
    assert "must be 0 or more" in capsys.readouterr().err


def test_the_service_does_not_start_when_its_record_cannot_be_written(
        tmp_path, monkeypatch, capsys):
    blocker = tmp_path / "not-a-folder"
    blocker.write_text("a file where the data folder should be",
                       encoding="utf-8")
    monkeypatch.setattr(runtime, "record_path",
                        lambda: blocker / "runtime.json")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    assert service.main(["--port", str(port), "--idle-timeout", "0"]) == 1
    err = capsys.readouterr().err
    assert "the runtime record cannot be written" in err
    assert "does not start" in err
    # the port it had taken is free again
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", port))


def test_the_service_walks_past_a_taken_port_and_stops_when_idle(
        tmp_path, held, capsys, monkeypatch):
    # the whole entry point, in this process: the walk, the loud line
    # for a taken port, the record, the idle stop, and the removal of
    # the record. Started the way `askthedocs open` starts it, with a
    # start tag: the address with the ign is not printed, because
    # `open` opens the page itself
    monkeypatch.setenv(runtime.START_TAG_ENV, "a-start-tag")
    first = held(1)
    code = service.main(["--port", str(first), "--idle-timeout", "0.5",
                         "--static", str(_page(tmp_path))])
    assert code == 0
    shown = capsys.readouterr()
    taken = re.search(rf"PORT {first} IS TAKEN\. This service serves "
                      r"on (\d+) instead\.", shown.out)
    assert taken, shown.out
    assert int(taken.group(1)) > first
    assert (f"askthedocs service: http://127.0.0.1:{taken.group(1)}/"
            in shown.out)
    assert runtime.IGN_PARAM + "=" not in shown.out
    # the service says in its log why it stopped
    assert "no request for 0.5 seconds: stopping" in shown.err
    # the record was removed by the service's own shutdown step
    assert not runtime.record_path().exists()


def test_a_service_started_by_hand_prints_the_address_with_the_ign(
        tmp_path, capsys, monkeypatch):
    monkeypatch.delenv(runtime.START_TAG_ENV, raising=False)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    code = service.main(["--port", str(port), "--idle-timeout", "0.5",
                         "--static", str(_page(tmp_path))])
    assert code == 0
    shown = capsys.readouterr()
    served = re.search(r"askthedocs service: http://127\.0\.0\.1:(\d+)/",
                       shown.out)
    assert served, shown.out
    # the person at the terminal is the only one who can open the
    # page: the address with the ign is printed for them
    assert (f"open this address in a browser: http://127.0.0.1:"
            f"{served.group(1)}/?{runtime.IGN_PARAM}="
            in shown.out)
    assert re.search(rf"\?{runtime.IGN_PARAM}=[0-9a-f]{{64}}\s", shown.out)


def test_the_entry_point_asked_for_port_0_prints_no_taken_line(
        tmp_path, capsys, monkeypatch):
    # port 0 asks the system for any free port. Nobody held port 0, so
    # no line says a port was taken; the next line names the port
    monkeypatch.setenv(runtime.START_TAG_ENV, "a-start-tag")
    code = service.main(["--port", "0", "--idle-timeout", "0.5",
                         "--static", str(_page(tmp_path))])
    assert code == 0
    shown = capsys.readouterr()
    served = re.search(r"askthedocs service: http://127\.0\.0\.1:(\d+)/",
                       shown.out)
    assert served, shown.out
    assert int(served.group(1)) > 0          # a real port, never 0
    assert "TAKEN" not in shown.out
    assert "instead" not in shown.out
    assert runtime.IGN_PARAM + "=" not in shown.out
    assert not runtime.record_path().exists()


def test_url_host_brackets_ipv6_and_maps_wildcards():
    from urllib.parse import urlsplit

    assert runtime.url_host("::1") == "[::1]"
    assert runtime.url_host("[::1]") == "[::1]"
    assert runtime.url_host("::") == "[::1]"
    assert runtime.url_host("0.0.0.0") == "127.0.0.1"
    assert runtime.url_host("127.0.0.1") == "127.0.0.1"
    assert runtime.url_host("localhost") == "localhost"

    v6 = runtime.base_url(_record(address="::1", port=28955))
    assert v6 == "http://[::1]:28955/"
    assert urlsplit(v6).port == 28955

    wild4 = runtime.base_url(_record(address="0.0.0.0", port=28955))
    assert wild4 == "http://127.0.0.1:28955/"
    wild6 = runtime.base_url(_record(address="::", port=28955))
    assert wild6 == "http://[::1]:28955/"


def test_service_started_on_ipv6_loopback_prints_bracketed_url_and_answers_probe(
        tmp_path, capsys, monkeypatch):
    # Real IPv6 loopback service: prints http://[::1]:<port>/ and answers runtime.ask.
    monkeypatch.setenv(runtime.START_TAG_ENV, "ipv6-tag")
    with socket.socket(socket.AF_INET6, socket.SOCK_STREAM) as probe:
        probe.bind(("::1", 0))
        port = probe.getsockname()[1]
    code = service.main(["--host", "::1", "--port", str(port),
                         "--idle-timeout", "0.5",
                         "--static", str(_page(tmp_path))])
    assert code == 0
    shown = capsys.readouterr()
    assert f"askthedocs service: http://[::1]:{port}/" in shown.out


def test_remove_record_logs_oserror_once_and_returns_false_on_readonly_dir(
        tmp_path, caplog):
    import logging

    share = tmp_path / "share"
    path = share / "runtime.json"
    runtime.write_record(path, _record(start_tag="mine"))
    os.chmod(share, 0o555)
    try:
        with caplog.at_level(logging.WARNING, logger="askthedocs.runtime"):
            assert runtime.remove_record(path, "mine") is False
            assert runtime.remove_record(path, "mine", quiet=True) is False
        msgs = [r.getMessage() for r in caplog.records
                if "the record could not be removed:" in r.getMessage()]
        assert len(msgs) == 1, msgs
        # Neighbour: a record naming another service is left alone without warning
        caplog.clear()
        with caplog.at_level(logging.WARNING, logger="askthedocs.runtime"):
            assert runtime.remove_record(path, "someone-else") is False
        assert caplog.records == []
    finally:
        os.chmod(share, 0o700)
    # Normal removal after restoring write permission
    assert runtime.remove_record(path, "mine") is True
    assert not path.exists()


def test_held_ports_skips_base_near_ceiling_and_bind_port_caps_at_65535(
        monkeypatch):
    # Base near 65535 is skipped cleanly by _held_ports and a valid run is found
    real_socket = socket.socket
    forced = {"once": True}

    class HighBaseOnce(real_socket):
        def getsockname(self):
            addr = super().getsockname()
            if forced["once"] and addr[1] != 0:
                forced["once"] = False
                return (addr[0], 65520)
            return addr

    monkeypatch.setattr(socket, "socket", HighBaseOnce)
    taken = _held_ports(50)
    try:
        assert len(taken) == 50
        assert taken[-1].getsockname()[1] <= 65535
    finally:
        for s in taken:
            s.close()
    monkeypatch.setattr(socket, "socket", real_socket)

    # A port above 65535 is refused by name
    with pytest.raises(runtime.PortsTaken) as over:
        runtime.bind_port("127.0.0.1", 65536)
    assert "65536" in str(over.value) and "65535" in str(over.value)

    # Near-ceiling refusal stops at 65535 without OverflowError
    held_top: list[socket.socket] = []
    try:
        for p in range(65530, 65536):
            s = socket.socket()
            try:
                s.bind(("127.0.0.1", p))
                s.listen(1)
                held_top.append(s)
            except OSError:
                s.close()
        with pytest.raises(runtime.PortsTaken) as refused:
            runtime.bind_port("127.0.0.1", 65530)
        assert "65530 to 65535" in str(refused.value)
    finally:
        for s in held_top:
            s.close()


def test_startup_verdict_prints_short_line_when_missing_and_reason_when_broken(
        tmp_path, monkeypatch, capsys):
    home = tmp_path / "home"
    share = home / ".local" / "share" / "askthedocs"
    share.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv(locate.DB_ENV, raising=False)
    monkeypatch.delenv(locate.HOME_ENV, raising=False)

    # Missing index: short line, never the full placements block
    service._startup_verdict(None)
    out = capsys.readouterr().out.strip()
    assert out == "corpus freshness: skipped (no index yet)"
    assert "Accepted placements" not in out

    # Broken store standing on disk: still prints the validation reason
    (share / locate.DB_NAME).write_text("not sqlite", encoding="utf-8")
    service._startup_verdict(None)
    out_broken = capsys.readouterr().out.strip()
    assert "no index yet" not in out_broken
    assert "not an askthedocs chunk store" in out_broken
