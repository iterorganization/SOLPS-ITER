"""Who the service answers. Every route that carries index content or
state answers only a request that proves itself: with the ign in a
header (a script, a command), or with the cookie the service sets for
the browser after ``askthedocs open`` opened the page with the ign in
the address. The page files stay open. Pinned here: the exchange and
its clean address, the refusals and their reasons, the second value a
rebuild from the page needs, the log line without the ign, the stop
address that takes the header only, and the stream that ends when the
server stops."""

import logging
import os
import threading
import time
import types
from pathlib import Path

from fastapi.testclient import TestClient

from askthedocs import runtime, service
from askthedocs.setup import run_setup
from tests.conftest import (make_indexable_checkout, make_store,
                            service_client)

IGN = bytes(range(32))
HEADER = {runtime.IGN_HEADER: IGN.hex()}
KEY_HEADER = service.PAGE_KEY_HEADER

# every route that carries index content or state, as a request to it
PROTECTED = [
    ("GET", "/search?q=drifts"),
    ("GET", f"/chunk/{'0' * 40}"),
    ("GET", "/status"),
    ("GET", "/corpus"),
    ("GET", "/reindex"),
    ("POST", "/reindex"),
    ("GET", "/reindex/events"),
    ("GET", "/session"),
    ("POST", "/shutdown"),
]

# the same routes, as the API listing names them
LISTED = {
    "/search?q=drifts": "/search",
    f"/chunk/{'0' * 40}": "/chunk/{chunk_id}",
    "/status": "/status",
    "/corpus": "/corpus",
    "/reindex": "/reindex",
    "/reindex/events": "/reindex/events",
    "/session": "/session",
    "/shutdown": "/shutdown",
}


def _web_client(tmp_path: Path) -> Path:
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text(
        "<!doctype html><title>askthedocs</title>", encoding="utf-8")
    return web


def _app(tmp_path: Path, **overrides):
    """A service with this module's ign, over the page files and no
    index, with its idle stop switched off."""
    options = dict(static_dir=_web_client(tmp_path), ign=IGN,
                   idle_timeout=0)
    options.update(overrides)
    return service.create_app(**options)


def _page(application) -> TestClient:
    """A browser that arrived the way ``askthedocs open`` brings one:
    on the address with the ign. It holds the cookie from then on."""
    client = TestClient(application)
    arrival = client.get("/", params={"ign": IGN.hex()},
                         follow_redirects=False)
    assert arrival.status_code == 307
    return client


# ------------------------------------------------------ the browser's arrival

def test_a_valid_ign_in_the_address_sets_the_cookie_and_sends_the_browser_on(
        tmp_path):
    client = TestClient(_app(tmp_path))
    answer = client.get("/", params={"ign": IGN.hex()},
                        follow_redirects=False)
    assert answer.status_code == 307
    assert answer.headers["location"] == "/"
    cookie = answer.headers["set-cookie"]
    assert cookie.startswith(f"{service.COOKIE_NAME}=")
    # hidden from page scripts, sent to this site only, and with no
    # "secure" flag: the address is plain HTTP
    assert "HttpOnly" in cookie
    assert "SameSite=strict" in cookie
    assert "Secure" not in cookie
    # the cookie holds a value of its own: the ign never sits in the
    # browser
    assert IGN.hex() not in cookie
    # the address without the ign serves the page as before
    assert client.get("/").status_code == 200


def test_the_rest_of_the_address_survives_the_exchange(tmp_path):
    client = TestClient(_app(tmp_path))
    answer = client.get("/", params={"ign": IGN.hex(), "q": "drift",
                                     "cluster": "docs"},
                        follow_redirects=False)
    assert answer.headers["location"] == "/?q=drift&cluster=docs"


def test_a_wrong_ign_in_the_address_is_refused_and_sets_no_cookie(tmp_path):
    client = TestClient(_app(tmp_path))
    for wrong in ("00" * 32, "not hex", IGN.hex()[:-1], ""):
        answer = client.get("/", params={"ign": wrong},
                            follow_redirects=False)
        assert answer.status_code == 401, wrong
        assert "set-cookie" not in answer.headers
        assert "askthedocs open" in answer.json()["detail"]


def test_the_page_address_without_an_ign_serves_the_page_and_sets_no_cookie(
        tmp_path):
    client = TestClient(_app(tmp_path))
    answer = client.get("/", follow_redirects=False)
    assert answer.status_code == 200
    assert "askthedocs" in answer.text
    assert "set-cookie" not in answer.headers


def test_without_a_web_client_the_page_address_says_so():
    client = TestClient(service.create_app(ign=IGN, idle_timeout=0))
    answer = client.get("/", follow_redirects=False)
    assert answer.status_code == 404
    assert "no web client" in answer.json()["detail"]


# ------------------------------------------------------------- the refusals

def test_every_route_with_content_or_state_refuses_an_unproven_request(
        tmp_path):
    client = TestClient(_app(tmp_path))
    for method, path in PROTECTED:
        answer = client.request(method, path)
        assert answer.status_code == 401, (method, path,
                                           answer.status_code)
        assert answer.headers["www-authenticate"] == runtime.IGN_HEADER
        assert runtime.IGN_HEADER in answer.json()["detail"]


def test_the_refusal_is_listed_on_every_route_of_the_api_listing(tmp_path):
    listing = _app(tmp_path).openapi()
    for method, request in PROTECTED:
        route = LISTED[request]
        answers = listing["paths"][route][method.lower()]["responses"]
        assert "401" in answers, (method, route)


def test_a_refused_rebuild_starts_no_job_and_runs_no_corpus_hash(
        tmp_path, monkeypatch):
    application = _app(tmp_path)
    hashes = []
    monkeypatch.setattr(application.state.gate, "hash",
                        lambda compute: hashes.append(1))
    client = TestClient(application)
    assert client.post("/reindex", params={"force": True}).status_code == 401
    assert client.post("/reindex").status_code == 401
    assert hashes == []
    assert application.state.reindex.status == "idle"


def test_each_refusal_names_its_situation_and_the_way_out(tmp_path):
    application = _app(tmp_path)
    nobody = TestClient(application).get("/session").json()["detail"]
    assert "no ign was sent" in nobody
    assert runtime.IGN_HEADER in nobody
    assert "runtime.json" in nobody and "askthedocs open" in nobody
    old = TestClient(application, cookies={
        service.COOKIE_NAME: "00" * 32}).get("/session").json()["detail"]
    assert "no valid ign for this service" in old
    assert "restarted" in old and "askthedocs open" in old
    other = TestClient(application, headers={
        runtime.IGN_HEADER: "00" * 32}).get("/session").json()["detail"]
    assert "does not match this service" in other
    # a header that is not the ign's text form is refused, never a crash
    odd = TestClient(application, headers={
        runtime.IGN_HEADER: "not hex"})
    assert odd.get("/session").status_code == 401
    # a header decides alone: a wrong one is refused beside a valid cookie
    both = TestClient(application, cookies={
        service.COOKIE_NAME: application.state.session.cookie},
        headers={runtime.IGN_HEADER: "00" * 32})
    assert both.get("/session").status_code == 401


def test_the_ign_in_a_header_opens_every_route(tmp_path):
    client = TestClient(_app(tmp_path), headers=HEADER)
    for method, path in PROTECTED:
        if path == "/reindex/events":
            # proven, then refused for its own reason: there is no
            # index here
            with client.stream("GET", path) as stream:
                assert stream.status_code == 503
            continue
        answer = client.request(method, path)
        assert answer.status_code != 401, (method, path)


def test_the_cookie_opens_every_route_but_the_stop(tmp_path):
    client = _page(_app(tmp_path))
    for method, path in PROTECTED:
        if path in ("/reindex/events", "/shutdown"):
            continue
        assert client.request(method, path).status_code != 401, (method, path)
    with client.stream("GET", "/reindex/events") as stream:
        assert stream.status_code == 503            # proven, no index
    # the stop is the one route a cookie never opens
    assert client.post("/shutdown").status_code == 401


# ----------------------------------------------- the session answer, the key

def test_the_session_answer_proves_the_service_and_hands_its_key_to_the_page_alone(
        tmp_path):
    application = _app(tmp_path)
    script = TestClient(application, headers=HEADER).get("/session").json()
    assert script["service"] == runtime.SERVICE_MARK
    assert script["pid"] == os.getpid()
    assert script["page_key"] is None
    key = _page(application).get("/session").json()["page_key"]
    assert len(key) == 64 and int(key, 16) >= 0
    assert key != IGN.hex()
    assert key != application.state.session.cookie


def _over_a_store(tmp_path):
    root = make_indexable_checkout(tmp_path / "tree")
    share = tmp_path / "share"
    run_setup(root / "SOLPS-ITER", share=share, install_icon=False)
    return service.create_app(db_path=share / "askthedocs.db",
                              repos={"SOLPS-ITER": root / "SOLPS-ITER"},
                              ign=IGN, idle_timeout=0)


def _settled(client) -> dict:
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        job = client.get("/reindex").json()
        if job["status"] in ("done", "failed"):
            return job
        time.sleep(0.1)
    raise AssertionError(f"the rebuild never settled: {job}")


def test_a_rebuild_from_the_page_needs_the_page_key_and_a_script_needs_none(
        tmp_path):
    application = _over_a_store(tmp_path)
    page = _page(application)
    script = TestClient(application, headers=HEADER)
    # the page without the key: refused by name, and nothing starts
    refused = page.post("/reindex", params={"force": True})
    assert refused.status_code == 403
    assert KEY_HEADER in refused.json()["detail"]
    assert application.state.reindex.status == "idle"
    # with the key the session answer handed it
    key = page.get("/session").json()["page_key"]
    started = page.post("/reindex", params={"force": True},
                        headers={KEY_HEADER: key})
    assert started.status_code == 202
    assert _settled(page)["status"] == "done"
    # a script sends the ign in the header and needs no key
    assert script.post("/reindex", params={"force": True}).status_code == 202
    assert _settled(script)["status"] == "done"
    # a wrong key is refused like a missing one
    wrong = page.post("/reindex", params={"force": True},
                      headers={KEY_HEADER: "00" * 32})
    assert wrong.status_code == 403


# ------------------------------------------------------------- the log line

def test_the_access_log_line_never_carries_the_ign_value():
    # the server's access record carries five values: the client, the
    # method, the path with its query string, the HTTP version, the
    # status
    def logged(path: str) -> str:
        record = logging.LogRecord(
            "uvicorn.access", logging.INFO, __file__, 1,
            '%s - "%s %s HTTP/%s" %d',
            ("127.0.0.1:60000", "GET", path, "1.1", 307), None)
        assert service.HideIgn().filter(record) is True
        return record.getMessage()

    hidden = logged(f"/?ign={IGN.hex()}&q=drift")
    assert IGN.hex() not in hidden
    assert hidden == ('127.0.0.1:60000 - "GET /?ign=<not logged>'
                      '&q=drift HTTP/1.1" 307')
    assert logged("/search?q=drifts") == (
        '127.0.0.1:60000 - "GET /search?q=drifts HTTP/1.1" 307')
    # the server's logging setup carries the filter, and a handler for
    # this service's own messages
    config = service._log_config()
    assert config["loggers"]["uvicorn.access"]["filters"] == ["hide_ign"]
    assert config["loggers"]["askthedocs"]["handlers"] == ["default"]


# ------------------------------------------------------------ the stop address

def test_the_stop_needs_the_ign_in_a_header_and_never_the_cookie(tmp_path):
    application = _app(tmp_path)
    page = _page(application)
    refused = page.post("/shutdown")
    assert refused.status_code == 401
    assert "A cookie is never enough" in refused.json()["detail"]
    # a service built by hand cannot stop itself, and says which
    # process it is
    script = TestClient(application, headers=HEADER)
    answer = script.post("/shutdown")
    assert answer.status_code == 500
    assert str(os.getpid()) in answer.json()["detail"]
    # one that can: it answers first, then stops
    stops = []
    application.state.stop = lambda: stops.append(1)
    assert script.post("/shutdown").json() == {"stopping": True}
    assert stops == [1]


def test_the_event_stream_ends_as_soon_as_the_server_begins_stopping(
        tmp_path):
    # over a store: without one the stream is refused before it opens
    application = service.create_app(
        db_path=make_store(tmp_path / "share"), repos={}, ign=IGN,
        idle_timeout=0, static_dir=_web_client(tmp_path))
    # an idle job slot holds a stream open for as long as the page
    # wants: only the server's own stop flag ends it
    application.state.server = types.SimpleNamespace(should_exit=True)
    client = service_client(application)
    read: list[tuple[int, bytes]] = []

    def body():
        with client.stream("GET", "/reindex/events") as response:
            read.append((response.status_code, response.read()))

    reader = threading.Thread(target=body, daemon=True)
    reader.start()
    reader.join(timeout=15)
    assert not reader.is_alive(), "the stream stayed open"
    assert read == [(200, b"")]


def test_session_cookie_name_is_scoped_by_port(tmp_path):
    """Two services (or SSH tunnels) on different local ports set distinct
    port-scoped cookie names so one never logs out the other."""
    ign_a = b"\x11" * 32
    ign_b = b"\x22" * 32
    web = _web_client(tmp_path)
    app_a = service.create_app(
        db_path=make_store(tmp_path / "share_a"), repos={}, ign=ign_a,
        idle_timeout=0, static_dir=web, port=28961)
    app_b = service.create_app(
        db_path=make_store(tmp_path / "share_b"), repos={}, ign=ign_b,
        idle_timeout=0, static_dir=web, port=28962)
    client_a = TestClient(app_a, base_url="http://127.0.0.1:28961")
    client_b = TestClient(app_b, base_url="http://127.0.0.1:28962")

    ra = client_a.get("/", params={"ign": ign_a.hex()}, follow_redirects=False)
    rb = client_b.get("/", params={"ign": ign_b.hex()}, follow_redirects=False)
    assert ra.status_code == 307 and rb.status_code == 307
    assert ra.headers["set-cookie"].startswith("askthedocs_session_28961=")
    assert rb.headers["set-cookie"].startswith("askthedocs_session_28962=")

    # Both cookies live side by side in a shared jar without colliding
    jar = {
        "askthedocs_session_28961": app_a.state.session.cookie,
        "askthedocs_session_28962": app_b.state.session.cookie,
    }
    assert TestClient(app_a, base_url="http://127.0.0.1:28961",
                      cookies=jar).get("/session").status_code == 200
    assert TestClient(app_b, base_url="http://127.0.0.1:28962",
                      cookies=jar).get("/session").status_code == 200


def test_cdn_api_docs_pages_are_disabled(tmp_path):
    """/docs and /redoc are disabled by default so air-gapped nodes never
    serve blank external-CDN pages."""
    client = TestClient(_app(tmp_path))
    assert client.get("/docs").status_code == 404
    assert client.get("/redoc").status_code == 404


def test_arrival_removes_redirect_file_counts_as_use_and_ignores_errors(
        tmp_path, monkeypatch):
    """A valid arrival removes the start tag's redirect file, counts as
    use for idle timeout, ignores cleanup OSError, and tolerates a second
    arrival when the file is already gone."""
    share = tmp_path / "share"
    share.mkdir()
    rec_path = share / "runtime.json"
    own_tag = "arrive_tag_1"
    other_tag = "arrive_tag_other"
    own_file = share / f"open-{own_tag}.html"
    other_file = share / f"open-{other_tag}.html"
    own_file.write_text("own", encoding="utf-8")
    other_file.write_text("other", encoding="utf-8")

    app = _app(tmp_path, idle_timeout=60, record_path=rec_path,
               start_tag=own_tag)
    app.state.session.last_use = 1.0
    client = TestClient(app)

    # Wrong ign leaves both the file and last_use untouched.
    bad = client.get("/", params={"ign": "00" * 32}, follow_redirects=False)
    assert bad.status_code == 401
    assert own_file.is_file()
    assert app.state.session.last_use == 1.0

    # Valid ign admits the page, advances last_use, and removes only its own file.
    ok = client.get("/", params={"ign": IGN.hex()}, follow_redirects=False)
    assert ok.status_code == 307
    assert "set-cookie" in ok.headers
    assert not own_file.exists()
    assert other_file.is_file()
    assert app.state.session.last_use > 1.0

    # A second arrival when the file is already gone still succeeds.
    ok2 = client.get("/", params={"ign": IGN.hex()}, follow_redirects=False)
    assert ok2.status_code == 307

    # An OSError during unlink never breaks arrival.
    own_file.write_text("locked", encoding="utf-8")

    def deny_unlink(self, *args, **kwargs):
        raise PermissionError("read-only folder")

    monkeypatch.setattr(Path, "unlink", deny_unlink)
    ok3 = client.get("/", params={"ign": IGN.hex()}, follow_redirects=False)
    assert ok3.status_code == 307


def test_service_stop_removes_only_its_own_redirect_file(tmp_path):
    """Shutting down a service removes its own redirect file and leaves
    another start's redirect file untouched."""
    share = tmp_path / "share"
    share.mkdir()
    rec_path = share / "runtime.json"
    own_tag = "stop_tag_own"
    other_tag = "stop_tag_other"
    own_file = share / f"open-{own_tag}.html"
    other_file = share / f"open-{other_tag}.html"
    own_file.write_text("own", encoding="utf-8")
    other_file.write_text("other", encoding="utf-8")

    app = _app(tmp_path, idle_timeout=0, record_path=rec_path,
               start_tag=own_tag)
    with TestClient(app):
        assert own_file.is_file()
    assert not own_file.exists()
    assert other_file.is_file()
