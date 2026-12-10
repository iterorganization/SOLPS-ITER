"""One-click launch: ``askthedocs open``, and its opposite,
``askthedocs stop``.

Both commands find the user's own service through the runtime record
(:mod:`askthedocs.runtime`), never through a port. On a shared
computer a port can belong to somebody else, and anything that
listens there could pass for the service. ``open`` starts a service
when none is running, waits until it answers, and opens the page in a
browser. ``stop`` asks the running service to stop itself. Neither
command sends a signal to any process.

Pure standard library, byte-identical behavior on macOS, Linux and
Windows. The per-OS split lives only in :mod:`askthedocs.shortcut`'s
writers and in three short branches here: the browser opener, the
detach flags, and the protection of the service log, which Windows
does not have.
"""

from __future__ import annotations

import html
import importlib.util
import json
import os
import secrets
import shlex
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import IO

from askthedocs import floor, locate, runtime

# the detached service's log: one file per user, in the askthedocs
# data folder (the default one, where the record lives), never in a
# checkout or wherever `open` ran. Its path prints at each start. It
# holds every search typed into the page and every passage opened, so
# it is readable by its owner alone, like the record.
SERVICE_LOG = "askthedocs-service.log"

# permission bits of the service log on macOS and Linux: readable and
# writable by its owner only. Windows has no such bits; there a file
# is protected by the user's own profile.
LOG_MODE = 0o600

# how long `open` waits for a service it started, and how long the
# commands wait for a service to stop after it accepted the request
START_TIMEOUT_S = 60.0
STOP_TIMEOUT_S = 12.0


def _is_ssh_session() -> bool:
    """True when running inside an SSH login session."""
    return bool(os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY"))


def _write_redirect_file(url: str) -> Path:
    """Write a private 0600 HTML redirect file in the user's askthedocs
    data folder so the session ign never appears on the browser opener's
    command line. Sweeps leftover redirect files from earlier starts while
    keeping this start's file intact."""
    share = locate.user_share()
    floor.ensure_private_dir(share)
    record = runtime.read_record(runtime.record_path())
    raw_tag = str(record.get("start_tag") or "") if record else ""
    safe_tag = runtime.safe_start_tag(raw_tag) or secrets.token_hex(8)
    path = share / f"{runtime.REDIRECT_PREFIX}{safe_tag}{runtime.REDIRECT_SUFFIX}"
    runtime.sweep_redirects(keep_name=path.name, folder=share)
    escaped = html.escape(url, quote=True)
    body = (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        f'<meta http-equiv="refresh" content="0;url={escaped}">\n'
        "<title>Opening askthedocs</title>\n"
        "</head>\n"
        "<body>\n"
        f"<script>window.location.replace({json.dumps(url)});</script>\n"
        f'<p><a href="{escaped}">Open askthedocs</a></p>\n'
        "</body>\n"
        "</html>\n"
    )
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, LOG_MODE)
    try:
        try:
            os.chmod(path, LOG_MODE)
        except OSError:
            pass
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(body)
    except BaseException:
        try:
            path.unlink()
        except OSError:
            pass
        raise
    return path


def _browser_commands(spec: str, target: str) -> list[list[str]]:
    """Parse a colon-separated $BROWSER specification into argv lists.
    Each entry may include %s, which *target* replaces; otherwise *target*
    is appended."""
    commands: list[list[str]] = []
    for raw in spec.split(os.pathsep):
        entry = raw.strip()
        if not entry:
            continue
        try:
            parts = shlex.split(entry)
        except ValueError:
            parts = entry.split()
        if not parts or "%s" in parts[0]:
            continue
        if any("%s" in part for part in parts):
            cmd = [part.replace("%s", target) for part in parts]
        else:
            cmd = [*parts, target]
        commands.append(cmd)
    return commands


def _launch_detached_browser(commands: list[list[str]]) -> bool:
    """Start the first launchable command from *commands* detached without
    waiting for it to exit.  A command that exits non-zero right away is
    treated as a failed launch and the next entry is tried."""
    for cmd in commands:
        try:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except OSError:
            continue
        try:
            rc = proc.wait(timeout=0.2)
        except subprocess.TimeoutExpired:
            return True
        if rc == 0:
            return True
    return False


def open_browser(url: str) -> bool:
    """Open the address in the default browser. Returns False when the
    opener could not run or reported a failure (no browser, no
    graphical session). The caller then prints the address, because
    the person has to carry it by hand.

    On all platforms the opener receives a private 0600 local redirect
    file rather than the URL with the ign, so the secret never appears
    on any command line. The file stays on disk until the service's
    arrival route admits the page (or the service stops), and any
    leftover file from an earlier start is swept on the next open.

    On Linux, when $BROWSER is set, the first launchable entry in that
    colon-separated list is started detached instead of xdg-open.

    The browser's own console noise never lands in the user's
    terminal: on a headless cluster the browser may complain for
    minutes about a missing system bus it will never find, and none
    of it is ours to show. The child gets the null streams."""
    browser_spec = os.environ.get("BROWSER", "")
    is_windows = os.name == "nt" or sys.platform == "win32"
    if (not is_windows
            and sys.platform.startswith("linux")
            and not _browser_commands(browser_spec, "x")
            and not os.environ.get("DISPLAY")
            and not os.environ.get("WAYLAND_DISPLAY")):
        return False
    redirect_path: Path | None = None
    opened = False
    try:
        redirect_path = _write_redirect_file(url)
        if is_windows:
            os.startfile(str(redirect_path))  # type: ignore[attr-defined]
            opened = True
            return True
        target = redirect_path.resolve().as_uri()
        if sys.platform == "darwin":
            done = subprocess.run(["open", target], check=False,
                                  stdin=subprocess.DEVNULL,
                                  stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL,
                                  timeout=15)
            opened = done.returncode == 0
            return opened
        browser_cmds = _browser_commands(browser_spec, target)
        if browser_cmds:
            opened = _launch_detached_browser(browser_cmds)
            return opened
        done = subprocess.run(["xdg-open", target], check=False,
                              stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL,
                              timeout=15)
        opened = done.returncode == 0
        return opened
    except (OSError, subprocess.TimeoutExpired):
        return False
    finally:
        if redirect_path is not None and not opened:
            try:
                redirect_path.unlink()
            except OSError:
                pass


def resolve_static() -> Path | None:
    """The certified web client, wherever this install can find one.

    1. ``ASKTHEDOCS_STATIC``: an explicit directory, honored
       verbatim (the service reads the same env at its own boot);
    2. the packaged copy: ``web/`` inside the installed package
       itself (the pip install carries the certified client,
       so the one-click works from any directory; held to the digest
       recorded in ``askthedocs/web/BUILD-CERT.txt`` by the test suite);
    3. absent: the service boots API-only; ``open`` explains and
       never opens the browser onto a bare 404 page.
    """
    env = os.environ.get("ASKTHEDOCS_STATIC")
    if env:
        return Path(env)
    packaged = Path(__file__).resolve().parent / "web"
    if (packaged / "index.html").is_file():
        return packaged
    return None


def _open_log(path: Path) -> tuple[IO[bytes], str | None]:
    """Open the service log for appending, readable by its owner
    alone. A new log is created with that protection. A log left by
    an earlier start keeps its content and gets the protection now.

    Returns the open file and one line to print when the protection
    could not be applied to an existing log (None in every other
    case): the file is not the user's own, or the system refuses the
    change. The service starts anyway and writes to that file."""
    if not hasattr(os, "fchmod"):
        return open(path, "ab"), None
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                     | os.O_APPEND, LOG_MODE)
    except FileExistsError:
        pass
    else:
        # new file: private from its first byte, whatever the system's
        # default permissions are
        return open(fd, "ab"), None
    fd = os.open(path, os.O_WRONLY | os.O_APPEND)
    try:
        os.fchmod(fd, LOG_MODE)
    except OSError as exc:
        reason = exc.strerror or str(exc)
        return open(fd, "ab"), (
            f"note: the service log {path} could not be made readable "
            f"by you alone ({reason}). The service starts anyway and "
            f"writes to it.")
    return open(fd, "ab"), None


def service_log_path() -> Path:
    """Where the service log lives: in the askthedocs data folder,
    beside the record of the running service, whatever folder
    ``open`` ran in. The folder is made when it does not exist.
    Raises ``OSError`` when it cannot be made."""
    folder = locate.user_share()
    floor.ensure_private_dir(folder)
    return folder / SERVICE_LOG


def spawn_service(first_port: int, host: str, idle_timeout: float,
                  start_tag: str) -> tuple[subprocess.Popen, Path, str | None]:
    """Start the service detached and return it with the path of its
    log and one line to print when that log could not be made
    readable by its owner alone (None when nothing is to print). The
    service tries *first_port* and takes the next free one. The start
    tag reaches it through the environment, which other users cannot
    read. The index resolves through the service's own ladder: nothing
    is duplicated here."""
    log_path = service_log_path()
    cmd = [sys.executable, "-m", "askthedocs.service",
           "--host", str(host), "--port", str(first_port),
           "--idle-timeout", repr(float(idle_timeout))]
    static = resolve_static()
    if static is not None:
        cmd += ["--static", str(static)]
    env = dict(os.environ)
    env[runtime.START_TAG_ENV] = start_tag
    kwargs: dict = {}
    if os.name == "nt":
        kwargs["creationflags"] = (
            getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "DETACHED_PROCESS", 0))
    else:
        kwargs["start_new_session"] = True
    log, note = _open_log(log_path)
    try:
        child = subprocess.Popen(cmd, stdout=log, stderr=log,
                                 stdin=subprocess.DEVNULL, env=env,
                                 **kwargs)
    finally:
        log.close()
    return child, log_path, note


def _is_other_host(record: dict) -> bool:
    """True when *record* names a host other than this one."""
    host = record.get("hostname")
    return bool(host) and host != socket.gethostname()


def _await_start(tag: str, child: subprocess.Popen,
                 timeout: float = START_TIMEOUT_S) -> tuple[str, object]:
    """Wait for the service this command started. Returns one of four
    outcomes, each with what is known about it:

    - ``("started", record)``: the record carries *tag* and that
      service accepts its ign.
    - ``("superseded", record)``: the record carries another tag and
      that service answers. A second start by the same user wrote the
      record after ours did.
    - ``("exited", code)``: the new process ended before it answered.
    - ``("timeout", None)``: nothing answered within *timeout*.
    """
    path = runtime.record_path()
    deadline = time.monotonic() + timeout
    while True:
        record = runtime.read_record(path)
        if (record is not None
                and not _is_other_host(record)
                and runtime.instance(record) is not None):
            if record["start_tag"] == tag:
                return "started", record
            return "superseded", record
        code = child.poll()
        if code is not None:
            return "exited", code
        if time.monotonic() >= deadline:
            return "timeout", None
        time.sleep(0.1)


def _running() -> tuple[dict, dict] | None:
    """The user's running service, as its record and the answer it
    gave to the instance check. None when no service of this user is
    running on this host: no record, a record from another host, a
    record left behind by a service that died, or another program on
    the recorded port all read the same."""
    record = runtime.read_record(runtime.record_path())
    if record is None or _is_other_host(record):
        return None
    answer = runtime.instance(record)
    if answer is None:
        return None
    return record, answer


def _service_on_another_node() -> dict | None:
    """The record of a service of this user that runs on ANOTHER node.
    `open` is about to start one on this node, and one service runs
    per user: the other stops when it reads the new record.  None when
    no record stands or when the record names this host (or no host)."""
    record = runtime.read_record(runtime.record_path())
    if record is None or not _is_other_host(record):
        return None
    return record


def _http_status(url: str, timeout: float = 3.0) -> int | None:
    """Status code of one GET, or None on any failure. HTTPError is
    a real answer (a 404 at the page root is how an API-only
    service says it has no web client mounted)."""
    import urllib.error
    try:
        with runtime._NO_PROXY_OPENER.open(url, timeout=timeout) as res:
            return int(res.status)
    except urllib.error.HTTPError as exc:
        return int(exc.code)
    except Exception:  # noqa: BLE001 - the probe degrades to unknown
        return None


def _probe_search(record: dict) -> tuple[int, str] | None:
    """One cheap search against the running service, carrying its
    ign: (status, detail), where detail is the service's own refusal
    text when it answered one (its 503s carry the full named reason:
    the accepted index placements and the fix). None when the probe
    itself got no answer: nothing is concluded from silence."""
    status, body = runtime.ask(record, "GET",
                               "/search?q=solver&limit=1")
    if status == 0:
        return None
    detail = ""
    if status != 200 and isinstance(body, dict):
        detail = str(body.get("detail", ""))
    return status, detail


def _report_blind_service(url: str, detail: str, *, fresh: bool) -> None:
    """Print why the (running or freshly started) service cannot
    search, in the service's own words, plus the remedy.

    The named-refusal rule holds end to end: the service answers a
    503 that names the accepted index placements and the fix, and
    the web client's error card swallows it (a generic 'may be
    unreachable'). This is the terminal's copy of that reason, so
    a store-blind service is diagnosed at the desktop in one line,
    never through a browser trip onto a failing page."""
    print(f"the service on {url} is running but cannot search:")
    for line in detail.splitlines() or [""]:
        print(f"  {line}")
    if fresh:
        print("the service was just started from THIS shell, and this "
              "shell sees no index: the reason above names the "
              "accepted placements and the variable that points at "
              "one. Export it, then start it again:")
    else:
        print("a service started from a shell that can see the index "
              "finds it; start a fresh one:")
    print(f"  {sys.argv[0]} open --restart")


def _by_hand(pid: int) -> str:
    """The line that tells a person how to stop a service that did not
    obey the stop request."""
    return f"stop it by hand: kill {pid}"


def _stop_service(record: dict) -> bool:
    """Ask the running service to stop itself, then wait for it to be
    gone. No signal is sent. When the service does not answer, or is
    still up after the wait, the message names its process number
    for a stop by hand. Returns True when the service is gone."""
    port, pid = record["port"], record["pid"]
    job = runtime.job_state(record)
    if job is not None and job.get("status") == "running":
        print(f"a rebuild is running (started "
              f"{job.get('started_at', '?')}); the service stops "
              f"anyway, and the rebuild finishes by itself")
    if runtime.request_shutdown(record) != 202:
        print(f"error: the service on port {port} did not accept the "
              f"stop request. Its process number is {pid}; "
              f"{_by_hand(pid)}", file=sys.stderr)
        return False
    deadline = time.monotonic() + STOP_TIMEOUT_S
    while time.monotonic() < deadline:
        if runtime.instance(record) is None:
            print(f"stopped the service on port {port} "
                  f"(process number {pid})")
            return True
        time.sleep(0.2)
    print(f"error: the service on port {port} (process number {pid}) "
          f"accepted the stop and is still running "
          f"{STOP_TIMEOUT_S:g} seconds later; {_by_hand(pid)}",
          file=sys.stderr)
    return False


def _web_stack_present() -> bool:
    """The [web] extra's two server libraries are importable. Probed
    BEFORE spawning so a base-only install hears the remedy in the
    terminal, not from a log after a timeout."""
    try:
        return (importlib.util.find_spec("fastapi") is not None
                and importlib.util.find_spec("uvicorn") is not None)
    except (ImportError, ValueError):
        return False


def _open_page(record: dict, static: Path | None, *,
               browser: bool | None = None) -> int:
    """Open the page of a running service and print the address. The
    address with the ign goes to the terminal only when no browser
    opened, because the person then has to carry it by hand."""
    url = runtime.base_url(record)
    runtime.sweep_redirects(keep_tag=str(record.get("start_tag") or ""))
    if static is None:
        print(f"api: {url} (API only)")
        return 0
    port = record["port"]
    host = socket.gethostname()
    forward = f"ssh -N -L {port}:127.0.0.1:{port} {host}"
    ign_url = runtime.ign_url(record)
    if browser is False or (browser is None and _is_ssh_session()):
        if browser is False:
            print("browser launch skipped (--no-browser).")
            print("Open this address in a web browser on this machine:")
            print(f"  {ign_url}")
            print("Or, to view from YOUR local machine over SSH:")
            print("  1. In a terminal on YOUR local machine, forward the port")
            print(f"     (replace '{host}' with your SSH login/host alias "
                  "if needed):")
            print(f"       {forward}")
            print("  2. In a web browser on YOUR local machine, open the "
                  "URL above.")
        else:
            print("SSH session detected: no browser was started on this host.")
            print("To view in a web browser on YOUR local machine:")
            print("  1. In a terminal on YOUR local machine, forward the port")
            print(f"     (replace '{host}' with your SSH login/host alias "
                  "if needed):")
            print(f"       {forward}")
            print("  2. In a web browser on YOUR local machine, open:")
            print(f"       {ign_url}")
            print("(Or, if you have X11/VNC on this host: "
                  "askthedocs open --browser")
            print(" — if no default browser is configured, run: "
                  "env BROWSER=firefox askthedocs open --browser)")
        return 0
    if open_browser(ign_url):
        print(f"open: {url}")
    else:
        print("no browser could be opened on this computer.")
        print("Open this address in a web browser on this machine "
              "(or run: env BROWSER=firefox askthedocs open --browser):")
        print(f"  {ign_url}")
        print("Or, to view from YOUR local machine over SSH:")
        print("  1. In a terminal on YOUR local machine, forward the port")
        print(f"     (replace '{host}' with your SSH login/host alias "
              "if needed):")
        print(f"       {forward}")
        print("  2. In a web browser on YOUR local machine, open the "
              "URL above.")
    return 0


def _folder_advice(exc: OSError) -> str:
    """The advice that fits the reason a data folder cannot be made or
    written: room for a disk or a quota that is full, the right to
    write for a permission."""
    import errno
    if exc.errno in (errno.ENOSPC, errno.EDQUOT):
        return "Make room in that folder, or ask your administrator."
    if exc.errno in (errno.EACCES, errno.EPERM, errno.EROFS):
        return "Get the right to write in that folder, or ask your administrator."
    return "Ask your administrator."


def open_cmd(first_port: int | None = None, host: str = "127.0.0.1",
             restart: bool = False, idle_timeout: float | None = None,
             browser: bool | None = None) -> int:
    """The ``askthedocs open`` body. Returns the exit code.

    A service of this user already running: ``open`` attaches to it
    and opens its page. Otherwise it starts one, on *first_port* or
    the next free port, and waits until it answers. With *restart*,
    the running service is stopped first: the stop is refused while a
    rebuild runs. *first_port* and *idle_timeout* apply when a
    service is started; None takes each default. A *first_port* of 0
    asks the system for any free port. *idle_timeout* zero
    switches the idle stop off. A data folder that cannot be made, or
    a service log that cannot be opened in it, ends the command with
    one sentence that names the folder and the reason, and the code 1."""
    start_port = (runtime.DEFAULT_PORT if first_port is None
                  else first_port)
    idle = (runtime.DEFAULT_IDLE_TIMEOUT if idle_timeout is None
            else idle_timeout)
    if idle < 0:
        print("error: --idle-timeout must be 0 or more", file=sys.stderr)
        return 1
    running = _running()
    if running is not None:
        record, _answer = running
        if not restart:
            url = runtime.base_url(record)
            if first_port is not None and record["port"] != first_port:
                print(f"note: the running service is on port "
                      f"{record['port']}. --port applies when a "
                      f"service starts; `askthedocs open --restart` "
                      f"moves it to another port.")
            if idle_timeout is not None:
                print("note: --idle-timeout applies when a service "
                      "starts; the running service keeps its own "
                      "value. `askthedocs open --restart` starts it "
                      "with the new one.")
            if _http_status(url) == 404:
                # an API-only service (or a stale one started before
                # a client existed): opening the browser lands on a
                # bare 404 page. Name it and hand over the
                # convergence verb instead of a browser trip to
                # nowhere.
                print(f"the service on {url} is API-only: it carries "
                      "no web client, so there is no page to open.")
                print("start a fresh one with the web version:")
                print(f"  {sys.argv[0]} open --restart")
                return 0
            probe = _probe_search(record)
            if probe is not None and probe[0] == 503:
                # a service whose index lookup sees nothing (an index
                # built into a moved home this service's shell never
                # knew, or no index at all): its 503 carries the full
                # named reason. Print it here; the page's error card
                # would swallow it, so the browser trip is skipped.
                _report_blind_service(url, probe[1], fresh=False)
                return 0
            print(f"askthedocs already running: opening {url}")
            return _open_page(record, resolve_static(), browser=browser)
        job = runtime.job_state(record)
        if job is not None and job.get("status") == "running":
            print(
                f"error: a rebuild is running (started "
                f"{job.get('started_at', '?')}); retry --restart when "
                "it lands; its progress is in the service log",
                file=sys.stderr)
            return 1
        if not _stop_service(record):
            return 1
        print("starting fresh with the current environment")
    else:
        elsewhere = _service_on_another_node()
        if elsewhere is not None:
            print(f"note: the record names a service on "
                  f"{elsewhere['hostname']} (port {elsewhere['port']}); "
                  "one service runs per user, so that one stops when "
                  "this one starts: point your browser and your tunnel "
                  "at this node")
    if not _web_stack_present():
        from askthedocs import floor
        pip = floor.pip_of_this_install()
        print("error: the web service needs the optional [web] extra. "
              f"Install with {pip} install "
              f"'tools/askthedocs[web]' from the clone root, or {pip} "
              "install './askthedocs[web]' from tools/", file=sys.stderr)
        return 1
    tag = secrets.token_hex(16)
    try:
        child, log_path, log_note = spawn_service(start_port, host, idle, tag)
    except OSError as exc:
        # The data folder could not be made, or its log could not be
        # opened in it (a quota that is full, a folder without the right
        # to write): one sentence with the place and the reason, never a
        # traceback. The failing path tells the two cases apart from any
        # other failure of the start, which is not caught here.
        share = locate.user_share()
        place = Path(exc.filename) if exc.filename else None
        if (place is None or not (place == share or place in share.parents
                                  or share in place.parents)):
            raise
        reason = exc.strerror or str(exc)
        print(f"error: the askthedocs data folder cannot be made or "
              f"written ({share}): {reason}. The service is not started. "
              f"{_folder_advice(exc)}", file=sys.stderr)
        return 1
    static = resolve_static()
    only = "" if static is not None else " (API only)"
    if start_port != 0:
        # port 0 asks the system for any free port: the address is
        # known only once the service answers, and is printed then
        print(f"starting askthedocs on "
              f"http://{runtime.url_host(host)}:{start_port}/{only}")
    print(f"service log: {log_path}")
    if log_note is not None:
        print(log_note)
    outcome, value = _await_start(tag, child)
    if outcome == "exited":
        print(f"error: the service ended at once with exit code "
              f"{value}; its log says why: {log_path}", file=sys.stderr)
        return 1
    if outcome == "timeout":
        print(f"error: the service did not answer within "
              f"{START_TIMEOUT_S:g} seconds; the log above names why",
              file=sys.stderr)
        return 1
    if outcome == "superseded":
        # two starts at once (a double click on the icon): the record
        # holds the service that wrote last. The one this command
        # started sees that the record no longer names it and stops
        # by itself; wait for that, then use the recorded service.
        try:
            child.wait(timeout=STOP_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            pass
        print(f"a second start was on its way at the same moment; "
              f"using the service already recorded on port "
              f"{value['port']}")
    record = value
    if start_port == 0:
        # nobody held port 0: the system chose the port, so there is
        # nothing to report about a taken port
        print(f"askthedocs serves on {runtime.base_url(record)}{only}")
    elif record["port"] != start_port:
        if first_port is not None:
            print(f"PORT {start_port} IS TAKEN, so askthedocs serves "
                  f"on {record['port']} instead.")
            print(f"Anything that points at {start_port} (a bookmark, "
                  f"a tunnel, a proxy) must point at "
                  f"{record['port']}.")
        else:
            print(f"port {start_port} is taken by another program, so "
                  f"askthedocs serves on {record['port']}.")
    url = runtime.base_url(record)
    probe = _probe_search(record)
    if probe is not None and probe[0] == 503:
        # the just-started service sees no index either (spawned from
        # this shell, which cannot see one): name it now rather than
        # letting the browser land on the failing page
        _report_blind_service(url, probe[1], fresh=True)
        return 0
    return _open_page(record, static, browser=browser)


def stop_cmd() -> int:
    """The ``askthedocs stop`` body. Returns the exit code."""
    record = runtime.read_record(runtime.record_path())
    if record is None:
        print("nothing to stop")
        return 0
    if _is_other_host(record):
        print(
            f"the recorded service runs on {record['hostname']} "
            f"(pid {record['pid']}, port {record['port']}); "
            "stop it there, or start a new one here with "
            "'askthedocs open'"
        )
        return 0
    if runtime.instance(record) is None:
        print("nothing to stop")
        return 0
    return 0 if _stop_service(record) else 1
