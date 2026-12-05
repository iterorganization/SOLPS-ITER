"""The running service: how it is found, recognized, and stopped.

The service, the ``open`` and ``stop`` commands, and any script that
calls the service share this module. It uses the standard library
only, so the commands work on an install that lacks the web service.

THE RECORD
    One small file per user, ``runtime.json``, in the askthedocs data
    folder (``~/.local/share/askthedocs/``). The service writes it
    right after it starts listening and removes it when it stops. The
    file holds six facts: the address and the port the service
    listens on, its process number, its ign, a start tag, and its
    start time, and the name of its host when the service could read
    it (a record without that name still counts). It is readable by
    its owner only.

THE IGN
    A random secret of 32 bytes, drawn by each service when it
    starts. Every request that carries index content or state must
    prove itself with the ign: in the ``X-Askthedocs-Ign`` header, or
    with the cookie the service sets for the browser after a valid
    ign. The ign lives in the service's memory and in the record. It
    is never put on the service's command line.

THE START TAG
    A random label that ``askthedocs open`` makes up before it starts
    a service, and hands to that service through the environment.
    When the record carries the label, ``open`` knows that the record
    was written by the service it started. A process number cannot
    prove that: the system assigns it, and it can belong to another
    process by the time it is checked.

A STALE RECORD
    A crash, a forced quit, or a power loss skips the shutdown step
    and leaves the record behind. A record counts only when the
    service at its address accepts its ign. Any other outcome means
    that no service of this user is running. The next start
    overwrites the file. Nothing here deletes a record it did not
    write.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import os
import re
import secrets
import socket
import urllib.error
import urllib.request
from pathlib import Path

from askthedocs import floor, locate

_log = logging.getLogger(__name__)

# The first port a service tries. When another program holds it, the
# service takes the next one, up to PORT_TRIES ports in all.
DEFAULT_PORT = 18400
PORT_TRIES = 50
MAX_PORT = 65535

# After this many seconds without a request the user caused, the
# service stops itself. Zero switches the stop off.
DEFAULT_IDLE_TIMEOUT = 14400

# The record's name inside the askthedocs data folder.
RECORD_NAME = "runtime.json"

# Naming of the private browser redirect file beside runtime.json.
REDIRECT_PREFIX = "open-"
REDIRECT_SUFFIX = ".html"

# The header that carries the ign, and the query parameter the
# browser's first arrival carries it in.
IGN_HEADER = "X-Askthedocs-Ign"
IGN_PARAM = "ign"

# The environment variable ``askthedocs open`` uses to hand a service
# its start tag.
START_TAG_ENV = "ASKTHEDOCS_START_TAG"

# The service's addresses for the instance check and for the stop.
SESSION_PATH = "/session"
SHUTDOWN_PATH = "/shutdown"
JOB_PATH = "/reindex"

# The marker the instance check looks for. An unrelated program that
# answers every request with a success status does not carry it.
SERVICE_MARK = "askthedocs"

# The record's six required fields and one optional cluster-host field.
RECORD_FIELDS = ("address", "port", "pid", "ign", "start_tag",
                 "started_at")
OPTIONAL_RECORD_FIELDS = ("hostname",)

# Dedicated opener that never routes loopback probes through http_proxy.
_NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class PortsTaken(Exception):
    """Every port of the walk is held by another program."""


def record_path() -> Path:
    """Where the record lives: the default askthedocs data folder,
    never a redirected index home. The commands must find the running
    service from any shell, whatever directory the index lives in."""
    return locate.user_share() / RECORD_NAME


def new_secret(nbytes: int = 32) -> bytes:
    """Random bytes from the system's own source."""
    return secrets.token_bytes(nbytes)


def valid_record(value: object) -> bool:
    """True when *value* is a complete record: the six required fields
    (plus the optional hostname field), each of its own kind. Anything
    else is read as no record."""
    if not isinstance(value, dict):
        return False
    keys = set(value)
    required = set(RECORD_FIELDS)
    allowed = required | set(OPTIONAL_RECORD_FIELDS)
    if not (required <= keys <= allowed):
        return False
    if "hostname" in value and not isinstance(value["hostname"], str):
        return False
    return (isinstance(value["address"], str)
            and isinstance(value["port"], int)
            and isinstance(value["pid"], int)
            and isinstance(value["ign"], str)
            and isinstance(value["start_tag"], str)
            and isinstance(value["started_at"], str))


def write_record(path: Path, record: dict) -> None:
    """Write the record so that its owner alone can read it, and so
    that a reader never sees it half written: the content goes to a
    temporary file beside the target, which then replaces the target
    in one step. Raises ``OSError`` when the folder or the file
    cannot be written."""
    floor.ensure_private_dir(path.parent)
    if not valid_record(record):
        raise ValueError(f"not a complete record: {sorted(record)}")
    tmp = path.with_name(
        f"{path.name}.{socket.gethostname()}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        if hasattr(os, "fchmod"):
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(record))
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    os.replace(tmp, path)


def read_record(path: Path) -> dict | None:
    """The record at *path*, or None when there is none, when it
    cannot be read, or when its content is not a complete record."""
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if valid_record(value) else None


def remove_record(path: Path, start_tag: str, *, quiet: bool = False) -> bool:
    """Remove the record while it still names the service that holds
    *start_tag*. A record that names another service is left alone,
    so a service stopping late never deletes its successor's record.
    Returns True when the file is gone."""
    record = read_record(path)
    if record is not None:
        if record["start_tag"] != start_tag:
            return False
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        except OSError as exc:
            if not quiet:
                _log.warning("the record could not be removed: %s",
                             exc.strerror or exc)
            return False
    try:
        return not path.exists()
    except OSError:
        return False


def safe_start_tag(start_tag: str) -> str:
    """Characters of *start_tag* that are safe inside a filename."""
    return re.sub(r"[^A-Za-z0-9._-]", "", start_tag)


def redirect_path(start_tag: str, folder: Path | None = None) -> Path | None:
    """Path of the private browser redirect file for *start_tag*, or None
    when *start_tag* carries no usable filename characters."""
    safe = safe_start_tag(start_tag)
    if not safe:
        return None
    base = folder if folder is not None else locate.user_share()
    return base / f"{REDIRECT_PREFIX}{safe}{REDIRECT_SUFFIX}"


def remove_redirect(start_tag: str, folder: Path | None = None) -> None:
    """Remove the browser redirect file for *start_tag*, if present.
    Ignores OSError so cleanup never turns a route or stop into an error."""
    path = redirect_path(start_tag, folder=folder)
    if path is None:
        return
    try:
        path.unlink()
    except OSError:
        pass


def sweep_redirects(*, keep_name: str | None = None,
                    keep_tag: str | None = None,
                    folder: Path | None = None) -> None:
    """Remove leftover browser redirect files in *folder* except the one
    named by *keep_name* or *keep_tag*. Ignores OSError."""
    base = folder if folder is not None else locate.user_share()
    if keep_name is None and keep_tag:
        safe = safe_start_tag(keep_tag)
        keep_name = (f"{REDIRECT_PREFIX}{safe}{REDIRECT_SUFFIX}"
                     if safe else None)
    try:
        entries = list(base.glob(f"{REDIRECT_PREFIX}*{REDIRECT_SUFFIX}"))
    except OSError:
        return
    for entry in entries:
        if keep_name is not None and entry.name == keep_name:
            continue
        try:
            entry.unlink()
        except OSError:
            pass


def url_host(address: str) -> str:
    """Format a bind address for use inside a URL authority.

    Wildcard bind addresses map to the local loopback they stand for
    (``0.0.0.0`` to ``127.0.0.1``, ``::`` to ``::1``), and IPv6
    literals are enclosed in brackets without double-bracketing an
    address that already carries them. Hostnames pass through."""
    raw = address.strip()
    if raw.startswith("[") and raw.endswith("]"):
        raw = raw[1:-1]
    if raw in ("", "0.0.0.0"):
        return "127.0.0.1"
    try:
        ip = ipaddress.ip_address(raw)
    except ValueError:
        return f"[{raw}]" if ":" in raw else raw
    if ip.version == 6:
        if ip.is_unspecified:
            return "[::1]"
        return f"[{raw}]"
    if ip.is_unspecified:
        return "127.0.0.1"
    return raw


def base_url(record: dict) -> str:
    """The page address of the recorded service, without the ign."""
    return f"http://{url_host(record['address'])}:{record['port']}/"


def ign_url(record: dict) -> str:
    """The address ``askthedocs open`` opens in a browser: the page
    address with the ign in the query string. The service answers it
    with a cookie and sends the browser on to the clean address."""
    return f"{base_url(record)}?{IGN_PARAM}={record['ign']}"


def bind_port(address: str, port: int, tries: int = PORT_TRIES
              ) -> socket.socket:
    """Bind a listening socket for the service, starting at *port*.

    Binding is the test: a port that another program holds cannot be
    bound, so the port that was bound is the port served, with no gap
    between the test and the bind. When the port is held, the next one
    is tried, up to *tries* ports (stopping at port 65535). Raises
    :class:`PortsTaken` when the port is out of range or all of them
    are held."""
    if port < 0 or port > MAX_PORT:
        raise PortsTaken(
            f"port {port} is outside the valid range 0 to {MAX_PORT}. "
            f"Start at another port: askthedocs open --port N")
    family, _, _, _, sockaddr = socket.getaddrinfo(
        address, None, type=socket.SOCK_STREAM,
        flags=socket.AI_PASSIVE)[0]
    upper = min(port + tries - 1, MAX_PORT)
    last: Exception | None = None
    for candidate in range(port, upper + 1):
        sock = socket.socket(family, socket.SOCK_STREAM)
        if os.name != "nt":
            # a restart right after a stop finds the old connections
            # still closing; this flag lets the same port be bound
            # again at once
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((sockaddr[0], candidate))
        except (OSError, OverflowError) as exc:
            sock.close()
            last = exc
            continue
        return sock
    raise PortsTaken(
        f"every port from {port} to {upper} on {address} "
        f"is held by another program (last error: {last}). Start at "
        f"another port: askthedocs open --port N")


def ask(record: dict, method: str, path: str, timeout: float = 3.0
        ) -> tuple[int, object]:
    """One request to the recorded service, with its ign in the
    header. Returns the status code and the JSON body (None when the
    body is not JSON). The status is 0 when nothing answered."""
    url = f"http://{url_host(record['address'])}:{record['port']}{path}"
    request = urllib.request.Request(
        url, method=method, headers={IGN_HEADER: record["ign"]})
    try:
        with _NO_PROXY_OPENER.open(request, timeout=timeout) as res:
            status, raw = int(res.status), res.read(65536)
    except urllib.error.HTTPError as exc:
        status, raw = int(exc.code), exc.read(65536)
    except Exception:  # noqa: BLE001 - nothing answered, or not in HTTP
        return 0, None
    try:
        return status, json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return status, None


def instance(record: dict) -> dict | None:
    """The instance check: the session answer of the recorded service
    when that service exists and accepts the ign of the record, None
    for every other outcome. A record from another host, a dead
    service, a stranger's program on the recorded port, and a refused
    connection all read the same: no service of this user is running
    on this host."""
    rec_host = record.get("hostname")
    if rec_host and rec_host != socket.gethostname():
        return None
    status, body = ask(record, "GET", SESSION_PATH)
    if status != 200 or not isinstance(body, dict):
        return None
    return body if body.get("service") == SERVICE_MARK else None


def job_state(record: dict) -> dict | None:
    """The recorded service's rebuild state, or None when it does not
    answer."""
    status, body = ask(record, "GET", JOB_PATH)
    return body if status == 200 and isinstance(body, dict) else None


def request_shutdown(record: dict) -> int:
    """Ask the recorded service to stop itself. Returns the status
    code of its answer, or 0 when nothing answered. No signal is
    sent: the service stops through its own shutdown step."""
    status, _body = ask(record, "POST", SHUTDOWN_PATH)
    return status
