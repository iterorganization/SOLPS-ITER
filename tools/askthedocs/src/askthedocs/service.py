"""FastAPI service over the chunk store.

Structure ≠ deployment: the chunk store +
``askthedocs.api`` are the persistence and domain layers; this module is a
thin HTTP wrapper over them.  Every route maps to exactly one library
call and adds only HTTP concerns — request validation, status codes,
JSON serialization.  Zero domain logic lives here, so search ranking,
provenance and staleness can never disagree between the CLI, the MCP
tools, the web index and this service: they are the same code.

Routes (machine-readable OpenAPI route list at /openapi.json):

- ``GET /search?q=&limit=&cluster=``  → :func:`askthedocs.api.search`
- ``GET /chunk/{chunk_id}``           → :func:`askthedocs.api.get`
- ``GET /status`` → staleness
  (:mod:`askthedocs.state` — re-hashes the corpus, ~1 s on the real
  1,954-source input set; content hashes, never mtimes)

Status-code contract (mirrors the CLI's exit codes 0/1/2):

- 200 OK — success; /status additionally reports ``"current"``
- 401 Unauthorized. The request proved nothing: no ign of this
  service in the ``X-Askthedocs-Ign`` header and no cookie of this
  service. Every route that carries index content or state answers
  this before any other work (see :mod:`askthedocs.runtime`)
- 403 Forbidden. POST /reindex came with the session cookie but
  without the page key header (a request from another page on the
  same computer)
- 404 Not Found — chunk ID unknown to the store
- 409 Conflict — /status found drift (the cron/hook gate: with
  ``curl --fail`` this exits nonzero exactly like ``askthedocs status``
  exit 1; the body carries the full evidence lists)
- 422 Unprocessable — request validation (empty q, limit out of range)
- 400 Bad Request — query invalid even in the quoted-fallback FTS5
  form, or empty after whitespace strip (library ``ValueError``)
- 503 Service Unavailable: the chunk store does not exist or carries
  no build manifest (run ``askthedocs setup`` first); also /status in the
  docker profile, where the reference repos are deliberately not
  mounted (they are host-side build inputs), so without repos the
  re-hash would see an empty corpus and lie "everything removed", and
  the route refuses with a pointer to host-side ``askthedocs status``;
  and /status WHILE A REBUILD JOB RUNS (the rebuild itself runs as a
  dedicated CHILD PROCESS, but the hash stays this process's work:
  a mid-run verdict would describe a store the landing job is about
  to replace, so the hash refuses until the job lands; the end-of-run
  check is then answered from the job's own result, never a re-hash
  racing the boundary)

Run (the README's Web section describes the first)::

    .venv/bin/askthedocs open                # starts the service when none runs, then opens the page
    .venv/bin/python -m askthedocs.service   # the same service, started by hand in a terminal

The service listens on 127.0.0.1, on port 18400 or the next free one.
It writes one record per user (``runtime.json`` in the askthedocs data
folder), which the ``open`` and ``stop`` commands read. Every route that
carries index content or state answers only a request that proves
itself with the ign of this run: a script sends the ign in the
``X-Askthedocs-Ign`` header, and the browser carries the cookie the
service sets after ``open`` opened the page with the ign. The page
files stay open. See :mod:`askthedocs.runtime`.

``ASKTHEDOCS_DB`` points the service at another store; the database
is only ever opened read-only (never-writer doctrine, ``askthedocs.search``).

**Serving the web build**: ``--static DIR`` (or the
``ASKTHEDOCS_STATIC`` env) mounts a built web client at ``/`` AFTER the
API routes, so ``npm run build:api`` output and the API answer from
one origin (the client's same-origin fetch contract: no
CORS, no second server).  Unset by default: the plain service exposes
only the API routes, and mounts never appear in /openapi.json.
"""

from __future__ import annotations

import asyncio
import copy
import hmac
import json
import logging
import os
from askthedocs._sqlite import sqlite3
import importlib.util
import re
import socket
import subprocess
import sys
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlencode

# the extras split: with the [web] extra absent, refuse with the
# named remedy instead of a traceback
try:
    _web_stack = (importlib.util.find_spec("fastapi") is not None
                  and importlib.util.find_spec("uvicorn") is not None)
except (ImportError, ValueError):
    _web_stack = False
if not _web_stack:
    from askthedocs import floor
    pip = floor.pip_of_this_install()
    sys.stderr.write(
        "askthedocs service: the web service is the optional [web] "
        f"extra. Install with {pip} install "
        f"'tools/askthedocs[web]' from the clone root, or "
        f"{pip} install './askthedocs[web]' from tools/\n")
    raise SystemExit(2)

from fastapi import (APIRouter, Depends, FastAPI, HTTPException,
                     Path as PathParam, Query, Request)
from fastapi.encoders import jsonable_encoder
from fastapi.responses import (FileResponse, JSONResponse,
                               RedirectResponse, StreamingResponse)
from pydantic import BaseModel, Field
from starlette.responses import Response
from starlette.staticfiles import StaticFiles

from askthedocs import (__version__, api, floor, locate, runtime, \
                     state, verdicts)
from askthedocs.reindexjob import write_json_atomic
from askthedocs.search import connect as _connect_ro


def _repos_now(application: FastAPI) -> dict[str, Path] | None:
    """The corpus universe for freshness checks: injected repos win
    (tests — an injected EMPTY dict is the deliberate container
    profile), otherwise the shared discovery ladder — the three known
    legs, on disk or not.  None means the ladder REFUSED: this
    service cannot see any corpus from where it was started, and the
    freshness routes must answer the named refusal, never crash (a
    machine with no checkout anywhere answers every leg carried or
    absent when the empty profile is deliberate, never a phantom
    drift against some package-adjacent directory that is not a
    repository)."""
    if application.state.repos is not None:
        return application.state.repos
    try:
        # the recorded root is read from the index home (it moved with
        # the index when the home is redirected)
        report = floor.check_floor(share=locate.index_home())
    except floor.UnreadablePathError:
        raise
    except floor.FloorError:
        return None
    repos = {floor.ITER_REPO: report.iter_path}
    for name in floor.OPTIONAL_REPOS:
        repos[name] = report.root / name
    return repos


def _require_repos(application: FastAPI) -> dict[str, Path]:
    """The corpus universe, or the named 503 when this service cannot
    see one ('is the index stale?' always has an answer)."""
    try:
        repos_now = _repos_now(application)
    except floor.UnreadablePathError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    if repos_now is None:
        try:
            recorded = floor.recorded_root(share=locate.index_home())
        except floor.UnreadablePathError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from None
        where = (f", the root setup recorded ({recorded}) is not "
                 "there anymore" if recorded is not None else "")
        raise HTTPException(
            status_code=503,
            detail="the corpus cannot be found from where this "
                   "service was started (no checkout beside it, no "
                   f"root recorded by setup{where}, no "
                   f"${floor.REPOS_ENV}); freshness cannot be judged. "
                   "Re-run `askthedocs setup` beside the corpus, or "
                   f"export {floor.REPOS_ENV}=/path/to/the/repos "
                   "and restart the service")
    return repos_now

# hard ceiling for ?limit=: the largest golden-query recall set
# measured on the real store is 4,139 chunks
MAX_LIMIT = 10_000

# env var the service reads for a non-default store when no --db is
# given; --db names one file directly and wins
DB_ENV = locate.DB_ENV  # single source of truth; the ladder honors it verbatim

_log = logging.getLogger("askthedocs.service")


def _require_db(application: FastAPI) -> Path:
    """The store path, or a 503 carrying the discovery-ladder failure
    verbatim (a store-less app is BUILT on purpose — see create_app —
    so its routes, not its import, carry the refusal)."""
    db = application.state.db_path
    if db is None:
        raise HTTPException(status_code=503,
                            detail=application.state.db_missing)
    return db

# env var for the optional web-client mount (``--static`` CLI
# flag); absent = API routes only
STATIC_ENV = "ASKTHEDOCS_STATIC"


# ------------------------------------------------------------- schemas
# Presentation models only: they shape OpenAPI/JSON, while every value
# comes from the library dataclasses (api.SearchHit / api.Chunk) — the
# provenance semantics are askthedocs.api's, never re-derived here.

class MatchedTermOut(BaseModel):
    """One query term present in the chunk + its occurrence count: the why-this-result panel's raw data."""

    term: str = Field(
        description="query term found in the chunk text (case-folded "
                    "token equality)")
    n: int = Field(
        description="occurrence count in the FULL chunk text: term "
                    "presence and frequency, never a per-term bm25 "
                    "decomposition")


class SearchHitOut(BaseModel):
    """One ranked match: provenance + highlighted snippet (no full text)."""

    chunk_id: str = Field(
        description="stable chunk ID: sha1(source + page + para-index)")
    source: str = Field(description="repo-relative source path: the citation")
    cluster: str = Field(
        description="cluster label, doc vs code: eirene_manual, …, "
                    "source_switch, fortran_source")
    section: str | None = Field(
        description="manual section / LOG date (YYYY.MM.dd) / Fortran unit")
    page: int | None = Field(description="1-based page for PDF chunks, else null")
    snippet: str = Field(description="match window with «highlight» marks")
    rank: float = Field(description="FTS5 bm25 score (lower = better)")
    matched_terms: list[MatchedTermOut] = Field(
        description="query terms present in this chunk with occurrence "
                    "counts, query order; term presence + frequency, "
                    "never a per-term score breakdown")
    score: float = Field(
        description="FTS5 bm25 as returned, no invented precision; "
                    "identical to rank; the "
                    "why-this-result panel's score")
    phrase_hit: bool = Field(
        description="implicit phrase tier marker: true exactly when "
                    "q was plain multi-term and this chunk contains its "
                    "tokens as ONE ADJACENT PHRASE: such hits rank "
                    "ahead of all others (bm25 still orders within each "
                    "tier, and rank/score stay pure bm25).  Single-term "
                    "and explicit-FTS5-syntax queries carry false on "
                    "every hit: no tier applied")
    identity: bool = Field(
        default=False,
        description="identity tier marker: true exactly when this "
                    "chunk's citation name (section) EQUALS q: trimmed, "
                    "case-insensitive, by the exact-key rule. "
                    "Identity hits rank FIRST (above the phrase tier); "
                    "membership, totals and facets never change: the "
                    "tier reorders hits q already returned")
    completion: bool = Field(
        default=False,
        description="type-ahead completion tier: true only on hits "
                    "from typeahead=true requests whose match extends the "
                    "unfinished last word of q as a prefix: they ride "
                    "BELOW the exact tier, never displacing it, and "
                    "committing drops them.  false on every committed "
                    "search hit")


class FacetOut(BaseModel):
    """One cluster chip: label + live match count."""

    cluster: str = Field(
        description="cluster label, e.g. eirene_manual, source_switch, "
                    "fortran_source")
    count: int = Field(
        description="matching chunks in this cluster: equals the total "
                    "of the same query filtered to this cluster")


class CompletionOut(BaseModel):
    """One /zero-hit-boundary completion: a real corpus word
    extending the query's last token that CO-OCCURS with the query's
    other terms, with its exact click-yield count."""

    word: str = Field(
        description="corpus word extending the query's unfinished last "
                    "token (index-enumerated, never guessed)")
    count: int = Field(
        description="exact hit count CHOOSING this word yields: the "
                    "full query with the last word substituted, the "
                    "cluster filter and plural widening included")
    adjacent: int = Field(
        default=0,
        description="Of count, how many hits carry the full term "
                    "sequence side-by-side in typed order (the "
                    "phrase tier): these words are offered first")


class SeparateTermOut(BaseModel):
    """One (c) escape-hatch term: a typed query term that yields
    hits as a one-term search: offered only when no extending word
    combines with the rest of the query."""

    term: str = Field(
        description="the typed term, runnable alone as one click")
    count: int = Field(
        description="exact solo hit count of the term (plural widening "
                    "included, cluster filter in force)")


class SearchOut(BaseModel):
    """Answer to one query: total match count + the best hits."""

    query: str
    total: int = Field(description="every matching chunk; hits may truncate")
    completions_total: int = Field(
        default=0,
        description="Size of the type-ahead completion tier: 0 on "
                    "committed searches and whenever the guard or query "
                    "shape suppresses it")
    facets: list[FacetOut] = Field(
        description="per-cluster match counts over ALL matches of q, "
                    "count-desc: the drill-in chips.  Computed WITHOUT "
                    "the cluster filter, so the chips keep every "
                    "cluster's count while one is selected")
    sources: list[str] = Field(
        description="distinct hit sources, best-rank order")
    did_you_mean: str | None = Field(
        default=None,
        description="The first recovery word on the zero-hit "
                    "boundary (a plain query matching nothing): the "
                    "side-by-side leader when one exists, else the yield "
                    "leader; grounded enumeration only, no fuzzy "
                    "guessing; null everywhere else")
    completions: list[CompletionOut] = Field(
        default=[],
        description="The corpus words extending the query's "
                    "unfinished last token that co-occur with its other "
                    "terms, with exact click-yield counts: side-by-side "
                    "words first, then same-chunk, each tier by yield; "
                    "present only on the zero-hit boundary")
    separate_terms: list[SeparateTermOut] = Field(
        default=[],
        description="The escape hatch, present only when no "
                    "extending word combines: each typed term with a "
                    "nonzero solo yield, as one-click one-term searches")
    absent_legs: list[str] = Field(
        default=[],
        description="optional corpus legs (SOLPS-GUI, SOLPS-Tutorials) "
                    "that were not on disk when this index was built, "
                    "so their content can never answer here: the "
                    "zero-hit card names them as places the answer "
                    "might still be; empty on every non-empty answer")
    hits: list[SearchHitOut]


class ChunkOut(BaseModel):
    """One chunk in full: provenance + complete text."""

    chunk_id: str = Field(description="stable chunk ID")
    source: str = Field(description="repo-relative source path: the citation")
    cluster: str = Field(description="cluster label, doc vs code")
    section: str | None = Field(description="manual section / LOG date / unit")
    page: int | None = Field(description="1-based page for PDF chunks, else null")
    text: str = Field(description="the complete chunk text")


class DriftOut(BaseModel):
    """drift evidence: ``<kind> <repo>/<path>`` labels, sorted;
    PRESENT legs only (an absent leg's sources are carried
    information, never phantom drift)."""

    new: list[str]
    changed: list[str]
    removed: list[str]


class LegOut(BaseModel):
    """One modal row's staleness verdict: repository or
    rerouted-module leg, in the same namespace the /corpus rows and
    the pinned commits use."""

    name: str = Field(
        description="leg name: a repository, or repo/modules/<name>")
    verdict: str = Field(
        description='"current" (on disk, matches) | "drifted" (on '
                    'disk, differs: see the counts) | "carried" '
                    '(not on disk; served verbatim from the index at '
                    'the pinned commit the corpus row shows) | '
                    '"absent" (an optional leg not on disk at build '
                    'time: never indexed, nothing to serve; the '
                    'zero-hit card names it as a place the answer '
                    'might still be)')
    new: int = Field(default=0, description="on-disk sources the "
                     "index never consumed (drifted legs only)")
    changed: int = Field(default=0, description="sources whose hash "
                         "differs (drifted legs only)")
    removed: int = Field(default=0, description="recorded sources "
                         "deleted from a PRESENT leg: deletions are "
                         "drift, never carry")
    carried_sources: int = Field(default=0, description="recorded "
                                 "sources served from the index "
                                 "(carried legs only)")


class StatusOut(BaseModel):
    """Staleness report: the HTTP face of ``askthedocs status``."""

    status: str = Field(description='"current" | "drift"')
    build_corpus_state: str = Field(
        description="sha256[:8] of the input state the index was built from")
    current_corpus_state: str = Field(
        description="sha256[:8] of the on-disk input state, re-hashed now")
    build_sources: int
    build_by_kind: dict[str, int]
    repos_present: int = Field(
        default=0, description="declared repositories with a directory "
        "on this machine: 0 with every leg carried is the decayed "
        "profile - the corpus this index was built from is no longer "
        "on this machine (the not-found state the chip and band show)")
    repos_root: str | None = Field(
        default=None, description="the repos root this check resolved "
        "(the parent of the SOLPS-ITER leg): the location the "
        "not-found band names when every repository has vanished "
        "from it")
    legs: list[LegOut] = Field(
        default_factory=list,
        description="per-leg verdicts, name-ascending: the chips the "
        "corpus modal renders beside its rows")
    drift: DriftOut


class ReindexOut(BaseModel):
    """The reindex job's state: POST /reindex starts it (202), GET
    /reindex reports it. One job per service at a time."""

    status: str = Field(description='"idle" | "running" | "done" | '
                                    '"failed"')
    started_at: str | None = Field(
        default=None, description="ISO 8601 UTC, when this job started")
    finished_at: str | None = Field(
        default=None, description="ISO 8601 UTC, when it finished")
    duration_s: float | None = Field(
        default=None, description="wall-clock seconds (done/failed "
                                  "only): the measured number the "
                                  "confirmation dialog quotes next time")
    error: str | None = Field(
        default=None, description="failure detail, named sources "
                                  "included (failed/only)")
    chunks_total: int | None = Field(
        default=None, description="the rebuilt store's chunk count "
                                  "(done only)")
    db_sha256_8: str | None = Field(
        default=None, description="sha256[:8] of the rebuilt store "
                                  "(done only)")
    carried_legs: list[str] = Field(
        default_factory=list,
        description="legs the rebuild carried at their pinned commits "
                    "(done only)")
    skipped_sources: list[str] = Field(
        default_factory=list,
        description="sources the rebuild could not read and skipped, "
                    "by name (done only): the index installed without "
                    "them and the summary file records each reason")
    drifted_legs: list[str] = Field(
        default_factory=list,
        description="the on-disk drift this job consumed (running/"
                    "done/failed)")
    update_notice: str | None = Field(
        default=None,
        description="checkout-moved-ahead notice when the checkout "
                    "moved past the last recorded install commit (done only)")
    frame: list[str] = Field(
        default_factory=list,
        description="the live progress display as text lines - the "
                    "SAME lines the CLI setup verb shows, captured "
                    "from the shared renderer and streamed by the "
                    "rebuild's child process: the current frame "
                    "while running, the closing frame when done, "
                    "empty when idle or before a job ever ran")


class CorpusRepoOut(BaseModel):
    """One indexed repository: name in the chunk-source
    namespace (repo, or repo/submodule for rerouted modules), the
    commit the corpus scan pinned, and its chunk count."""

    name: str = Field(
        description="repository (or repository/submodule) in the "
                    "chunk-source namespace")
    commit: str | None = Field(
        default=None,
        description="the commit the corpus scan pinned (None when no "
                    "build summary sits beside the store: the honest "
                    "absence, never a guessed ref)")
    chunks: int = Field(description="chunks indexed from this repository")
    linkable: bool = Field(
        default=True,
        description="false when NO public repository exists for this "
                    "row (a non-public submodule: adas, whose repo "
                    "answers 404): the row shows its pinned commit but "
                    "never renders a link")


class CorpusOut(BaseModel):
    """what the landing's corpus line and repository modal show:
    when this index was built and exactly what it holds."""

    built_at: str = Field(
        description="when the store file was written (ISO 8601 UTC): "
                    "the artifacts are deliberately timestamp-free "
                    "for byte reproducibility, so this is the FILE's "
                    "build time, never baked into artifact bytes")
    repos: list[CorpusRepoOut] = Field(
        description="every indexed repository with its pinned commit "
                    "and chunk count, name-ascending")


class ErrorResponse(BaseModel):
    detail: str


class SessionOut(BaseModel):
    """The instance check's answer. It proves that the service at this
    address is the one the record names, and it hands the page the
    second value that a rebuild request needs."""

    service: str = Field(
        default=runtime.SERVICE_MARK,
        description='"askthedocs". A command checks for this marker '
        "before it trusts a runtime record, because an unrelated "
        "program can answer any request with a success status")
    pid: int = Field(
        description="this service's process number, for a stop by hand "
        "when the service does not answer")
    started_at: str = Field(
        description="ISO 8601 UTC, when this service started")
    page_key: str | None = Field(
        default=None,
        description="the second value for a rebuild request. Present "
        "only when the request came with the session cookie, because "
        "only the page this service serves can read this answer")


class ShutdownOut(BaseModel):
    """The answer to a stop request. The service stops itself right
    after sending it."""

    stopping: bool = Field(
        default=True,
        description="the stop was accepted and is under way")


# ------------------------------------------------ the ign and the browser
# Every route that carries index content or state answers only a
# request that proves itself. A script proves itself with the ign in a
# header. A browser proves itself with a cookie, which the service
# sets once: after the browser arrived on the page address with the
# ign in the query string. The page files stay open, they carry no
# index content. See askthedocs.runtime for the ign and the record.

EVENTS_PATH = "/reindex/events"

# cookie name prefix: the port is appended when known (from the request
# Host or the bound port) so two services or SSH tunnels on different
# local ports never overwrite each other's cookie
COOKIE_NAME = "askthedocs_session"


def _cookie_name(request: Request, port: int | None = None) -> str:
    """Port-scoped session cookie name for *request*."""
    req_port = request.url.port or port
    return f"{COOKIE_NAME}_{req_port}" if req_port else COOKIE_NAME

# the header the page uses to send the second value on a rebuild
PAGE_KEY_HEADER = "X-Askthedocs-Page-Key"

# the marker a refused request's 401 carries, naming the header the
# service wants
_CHALLENGE = {"WWW-Authenticate": runtime.IGN_HEADER}


class _Session:
    """The secrets of one running service, and the time of its last
    use. A new one is drawn at every start, so a restart leaves every
    cookie and every ign of the run before invalid."""

    def __init__(self, ign: bytes | None = None,
                 idle_timeout: float | None = None,
                 port: int | None = None) -> None:
        self.ign = ign if ign is not None else runtime.new_secret()
        # the browser's cookie holds a random value of its own, so the
        # ign itself never sits in the browser
        self.cookie = runtime.new_secret().hex()
        # the second value: it travels only in the body of the session
        # answer, which no other page on this computer can read, so a
        # rebuild request that carries it comes from this page
        self.page_key = runtime.new_secret().hex()
        self.idle_timeout = (runtime.DEFAULT_IDLE_TIMEOUT
                             if idle_timeout is None else idle_timeout)
        self.port = port
        self.last_use = time.monotonic()
        self.started_at = _utcnow()


def _sent_ign(request: Request) -> bytes | None:
    """The ign the request sent in its header, as bytes. None when the
    header is absent. Empty bytes when the header is there but is not
    the ign's text form, so a value of any shape can be compared
    without failing the check."""
    sent = request.headers.get(runtime.IGN_HEADER)
    if sent is None:
        return None
    try:
        return bytes.fromhex(sent)
    except ValueError:
        return b""


def _proof(request: Request, session: _Session) -> str | None:
    """How the request proved itself: ``"ign"`` when its header carries
    this service's ign, ``"cookie"`` when it carries this service's
    cookie, None when it proved nothing. A header that is present
    decides alone: a wrong one is refused even beside a valid cookie.
    The comparisons run in constant time on bytes."""
    sent = _sent_ign(request)
    if sent is not None:
        return "ign" if hmac.compare_digest(sent, session.ign) else None
    cookie = request.cookies.get(_cookie_name(request, session.port))
    if cookie is not None and hmac.compare_digest(
            cookie.encode("utf-8"), session.cookie.encode("ascii")):
        return "cookie"
    return None


def _refusal_detail(request: Request, port: int | None = None) -> str:
    """Why a request was refused, with the way out."""
    if request.headers.get(runtime.IGN_HEADER) is not None:
        return ("the ign in the X-Askthedocs-Ign header does not match "
                "this service. Each service draws its ign when it "
                "starts, so a value from before a restart is not "
                "valid. The current ign is in runtime.json, in the "
                "askthedocs data folder.")
    if request.cookies.get(_cookie_name(request, port)) is not None:
        return ("this browser carries no valid ign for this service. "
                "The service was restarted since its cookie was set, "
                "or the cookie belongs to another service. Run "
                "`askthedocs open` and use the tab it opens.")
    return ("no ign was sent. Every request that carries index content "
            "or state needs one. A script sends it in the "
            "X-Askthedocs-Ign header; the value is in runtime.json, in "
            "the askthedocs data folder. A browser receives a cookie "
            "when `askthedocs open` opens the page.")


class HideIgn(logging.Filter):
    """Keeps the ign value out of the access log. The browser's first
    arrival carries the ign in the query string, and the server's
    access log would write that line as it is. This filter replaces
    the value with a marker, so the log still shows that the arrival
    happened and never shows the ign."""

    _in_address = re.compile(
        "([?&]" + re.escape(runtime.IGN_PARAM) + "=)[^&]*")

    def filter(self, record: logging.LogRecord) -> bool:
        # the server's access records carry five values, the third
        # being the requested path with its query string
        args = record.args
        if (isinstance(args, tuple) and len(args) == 5
                and isinstance(args[2], str)
                and f"{runtime.IGN_PARAM}=" in args[2]):
            hidden = self._in_address.sub(r"\1<not logged>", args[2])
            record.args = (args[0], args[1], hidden, args[3], args[4])
        return True


def _log_config() -> dict:
    """The server's own logging setup, with two additions: the filter
    that keeps the ign out of the access log, and a handler for this
    service's own messages, so the reason it gives when it stops
    itself reaches the log."""
    import uvicorn
    config = copy.deepcopy(uvicorn.config.LOGGING_CONFIG)
    config["filters"] = {"hide_ign": {"()": HideIgn}}
    config["loggers"]["uvicorn.access"]["filters"] = ["hide_ign"]
    # the server's default setup names the server's own loggers only,
    # so a message of this service below the warning level would reach
    # no handler at all
    config["loggers"]["askthedocs"] = {
        "handlers": ["default"], "level": "INFO", "propagate": False}
    return config


class _Housekeeping:
    """One background thread per service. Once a second it asks two
    questions and stops the service on a yes.

    1. Does the record still name this service? Another start by the
       same user can overwrite the record a moment after this service
       wrote it. The record then names that other service, and this
       one stops, so one user is left with one service.
    2. Has the service been idle for the whole idle time? Use is a
       request the user caused. The event stream of an open tab is
       not use, so a tab that nobody looks at does not keep the
       service alive.

    Neither stop runs while a rebuild is running: the stop waits
    until the rebuild has landed."""

    INTERVAL_S = 1.0
    MISSING_LIMIT = 2

    #: what a check decided
    SUPERSEDED = "superseded"
    IDLE = "idle"

    def __init__(self, application: FastAPI) -> None:
        self.application = application
        self.done = threading.Event()
        self._missing_checks = 0

    def wanted(self) -> bool:
        """True when there is anything to watch: an idle time, or a
        record that could be replaced."""
        state = self.application.state
        return (state.session.idle_timeout > 0
                or state.record_path is not None)

    def decision(self) -> str | None:
        """What the current facts call for, or None when the service
        keeps running."""
        state = self.application.state
        if state.gate.job_running():
            return None
        if state.record_path is not None and state.start_tag is not None:
            try:
                raw = state.record_path.read_text(encoding="utf-8")
            except FileNotFoundError:
                self._missing_checks += 1
                if self._missing_checks >= self.MISSING_LIMIT:
                    return self.SUPERSEDED
            except OSError as exc:
                self._missing_checks = 0
                _log.warning("could not read runtime record %s (%s); "
                             "keeping service running",
                             state.record_path, exc)
            else:
                self._missing_checks = 0
                try:
                    value = json.loads(raw)
                except ValueError:
                    value = None
                if (runtime.valid_record(value)
                        and value["start_tag"] != state.start_tag):
                    return self.SUPERSEDED
        timeout = state.session.idle_timeout
        if timeout > 0 and time.monotonic() - state.session.last_use >= timeout:
            return self.IDLE
        return None

    def run(self) -> None:
        state = self.application.state
        while not self.done.wait(self.INTERVAL_S):
            try:
                decision = self.decision()
            except Exception:  # noqa: BLE001 - one failed check must
                _log.warning("a background check of the service failed",
                             exc_info=True)   # never end the others
                continue
            if decision is None:
                continue
            if decision == self.IDLE:
                _log.info("no request for %s seconds: stopping",
                          state.session.idle_timeout)
            elif self._missing_checks >= self.MISSING_LIMIT:
                _log.info("the runtime record is gone: stopping")
            else:
                _log.info("the runtime record names another service of "
                          "this user: stopping")
            stop = getattr(state, "stop", None)
            if stop is None:
                _log.error("this service cannot stop itself: it was "
                           "not started through its own entry point")
                return
            stop()
            return


@asynccontextmanager
async def _lifespan(application: FastAPI):
    """Runs while the service is up. At the start it begins the
    background checks and, when started through the entry point, launches
    the startup freshness check in a daemon thread so a slow disk never
    blocks boot. At the stop it ends them and removes the record, but
    only while the record still names this service."""
    housekeeping = _Housekeeping(application)
    if housekeeping.wanted():
        threading.Thread(target=housekeeping.run, daemon=True,
                         name="askthedocs-housekeeping").start()
    if getattr(application.state, "run_startup_verdict", False):
        db_arg = getattr(application.state, "startup_verdict_db", None)
        threading.Thread(target=_startup_verdict, args=(db_arg,),
                         daemon=True,
                         name="askthedocs-startup-verdict").start()
    try:
        yield
    finally:
        housekeeping.done.set()
        state = application.state
        if state.record_path is not None and state.start_tag is not None:
            runtime.remove_record(state.record_path, state.start_tag)
            state.record_cleanup_attempted = True
        if state.start_tag is not None:
            folder = (state.record_path.parent
                      if state.record_path is not None
                      else locate.user_share())
            runtime.remove_redirect(state.start_tag, folder=folder)


# ---------------------------------------------------------------- app

class _ReindexJob:
    """One rebuild job's mutable state. The lock guards both the
    double-trigger and every snapshot read through :meth:`out` (no
    unlocked torn reads).
    The rebuild itself runs as a DEDICATED CHILD PROCESS the
    supervision thread spawns and watches; the child's display frames
    cross through the frame file it streams, which GET /reindex
    serves."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.status = "idle"
        self.started_at: str | None = None
        self.finished_at: str | None = None
        self.duration_s: float | None = None
        self.error: str | None = None
        self.chunks_total: int | None = None
        self.db_sha256_8: str | None = None
        self.carried_legs: list[str] = []
        self.skipped_sources: list[str] = []
        self.drifted_legs: list[str] = []
        self.update_notice: str | None = None
        # where the child streams its display frames (None until the
        # app resolves a store): GET /reindex serves this file's
        # content so the web progress modal replays the exact CLI
        # lines
        self.frame_file: Path | None = None
        self._t0: float | None = None

    def begin(self, drifted: list[str]) -> bool:
        """Claim the job slot; False when one is already running."""
        with self.lock:
            if self.status == "running":
                return False
            self.status = "running"
            self.started_at = _utcnow()
            self.finished_at = None
            self.duration_s = None
            self.error = None
            self.chunks_total = None
            self.db_sha256_8 = None
            self.carried_legs = []
            self.skipped_sources = []
            self.drifted_legs = list(drifted)
            self.update_notice = None
            self._t0 = time.monotonic()
            return True

    def finish(self, summary: dict) -> None:
        with self.lock:
            self.finished_at = _utcnow()
            self.duration_s = time.monotonic() - (self._t0 or
                                                  time.monotonic())
            self.chunks_total = summary.get("chunks", {}).get("total")
            self.db_sha256_8 = (summary.get("db_sha256") or "")[:8]
            self.carried_legs = list((summary.get("carry") or {})
                                     .get("legs") or [])
            self.skipped_sources = list(
                summary.get("failed_sources") or [])
            self.update_notice = summary.get("update_notice") or None
            self.status = "done"

    def fail(self, message: str) -> None:
        with self.lock:
            self.finished_at = _utcnow()
            self.duration_s = time.monotonic() - (self._t0 or
                                                  time.monotonic())
            self.error = message
            self.status = "failed"

    def read_frame(self) -> list[str]:
        """Read the child's current frame file off disk (safe to run in a
        worker thread)."""
        with self.lock:
            frame_file = self.frame_file
            started_at = self.started_at
        if frame_file is None or started_at is None:
            return []
        try:
            return list(json.loads(
                frame_file.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return []  # not written yet, or mid-replace: the next poll serves it

    def out(self, *, frame: list[str] | None = None) -> ReindexOut:
        # the frame file serves only after a job has begun in THIS
        # process: before that (idle at boot) it may not exist, or may
        # hold a closing frame an earlier service generation left -
        # the honest idle answer is empty
        if frame is None:
            frame = self.read_frame()
        with self.lock:
            return ReindexOut(
                status=self.status, started_at=self.started_at,
                finished_at=self.finished_at, duration_s=self.duration_s,
                error=self.error, chunks_total=self.chunks_total,
                db_sha256_8=self.db_sha256_8,
                carried_legs=list(self.carried_legs),
                skipped_sources=list(self.skipped_sources),
                drifted_legs=list(self.drifted_legs),
                update_notice=self.update_notice,
                frame=list(frame))


# ------------------------------------------- corpus-wide operations
# The freshness re-hash and the rebuild were both
# full-corpus, GIL-bound python in this ONE process; run concurrently,
# each halved the other (measured: a 2.6 s hash stretched to 10.2 s
# beside a job, +5 s on the job itself, and the stacked back-to-back
# variant reached 47-93 s).  The rebuild moved
# itself into a DEDICATED CHILD PROCESS (own interpreter, own GIL), so
# the indexer can no longer contend with anything here; what stays
# in-process is the corpus HASH, and the classes below keep it
# single-flight and excluded while a job runs, with the end-of-run
# verdict coming from the rebuild's own result.

class _JobRunning(Exception):
    """Raised inside the gate when a corpus hash is refused because a
    rebuild job holds the corpus (the route answers the named 503)."""


class _InFlightHash:
    """One running corpus hash plus its result: every caller that
    arrives while it runs waits on this holder and shares the SAME
    answer (single-flight — no stacking from any client, ever)."""

    def __init__(self) -> None:
        self.done = threading.Event()
        self.result: list | None = None
        self.error: BaseException | None = None

    def wait(self) -> list:
        self.done.wait()
        if self.error is not None:
            raise self.error
        return self.result  # type: ignore[return-value]


class _CorpusGate:
    """Mutual exclusion of corpus-wide operations, one per app.

    - :meth:`hash` runs the caller's compute as the ONE shared corpus
      hash: concurrent callers share the in-flight result; a hash
      STARTING while a job holds the corpus raises :class:`_JobRunning`
      (the mid-run named 503).
    - :meth:`claim_job` / :meth:`release_job` bracket a rebuild job
      (from the successful double-trigger claim to the child process
      landing): no hash may start under it — a mid-run verdict would
      describe a store the landing job is about to replace.
    - the post-job verdict (:meth:`stash_verdict` / :meth:`take_verdict`)
      answers the immediate after-done freshness check from what the
      just-finished rebuild consumed, so no hash ever races the
      boundary.  Served briefly to the connection that polled the job
      (the done-branch check rides the polling page's keep-alive socket;
      a reloaded page always asks from a NEW socket, so it re-hashes and
      a cancelled done-branch check can never leak its "current" into a
      later page-load verdict).  Under push, every ATTACHED event stream
      is registered as a watcher and receives the post-job verdict on
      its terminal event (matched by attachment rather than sample
      phase, so even a job shorter than one sample delivers its verdict
      to every open tab).  Any other check, or any check after the
      window, re-hashes as always.
    """

    # how long the post-job verdict answers (seconds): comfortably
    # more than the client's 2 s poll tick between the job landing and
    # its verdict refresh, and far less than any human-paced re-open
    VERDICT_VALID_S = 10.0

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._inflight: _InFlightHash | None = None
        self._job = False
        self._verdict: StatusOut | None = None
        self._verdict_peer: tuple | None = None
        self._verdict_streams: set[object] = set()
        self._verdict_until = 0.0
        self._poll_peer: tuple | None = None
        self._streams: set[object] = set()

    def hash(self, compute):
        """Run *compute* (the corpus re-hash) as the one shared
        in-flight hash; waiters share its result.  Never holds the
        lock while computing."""
        with self._lock:
            if self._job:
                raise _JobRunning()
            if self._inflight is not None:
                inflight = self._inflight
                wait = True
            else:
                inflight = _InFlightHash()
                self._inflight = inflight
                wait = False
        if wait:
            return inflight.wait()
        try:
            inflight.result = compute()
        except BaseException as exc:
            inflight.error = exc
            raise
        finally:
            with self._lock:
                self._inflight = None
            inflight.done.set()
        return inflight.result

    def claim_job(self) -> None:
        """The corpus is held by a rebuild job: hashes starting now
        refuse until it lands.  A new job also voids any leftover
        post-job verdict: its "built just now" would describe the
        previous build."""
        with self._lock:
            self._job = True
            self._verdict = None
            self._verdict_peer = None
            self._verdict_streams.clear()

    def release_job(self) -> None:
        with self._lock:
            self._job = False

    def job_running(self) -> bool:
        with self._lock:
            return self._job

    def note_poll(self, peer: tuple | None) -> None:
        """Remember the peer (host, port) of a /reindex request: the
        polling page's keep-alive socket is the connection the
        done-branch freshness check arrives on, which is the one
        connection the post-job verdict may be served to."""
        with self._lock:
            self._poll_peer = tuple(peer) if peer is not None else None

    def note_stream(self, peer: object | None) -> None:
        """Register an attached event stream as a watcher of the active
        job so every open tab receives the post-job verdict."""
        if peer is None:
            return
        key = tuple(peer) if isinstance(peer, (list, tuple)) else peer
        with self._lock:
            self._streams.add(key)

    def end_stream(self, peer: object | None) -> None:
        """Remove a stream registration when that stream ends, leaving
        every other open tab's claim intact."""
        if peer is None:
            return
        key = tuple(peer) if isinstance(peer, (list, tuple)) else peer
        with self._lock:
            self._streams.discard(key)
            self._verdict_streams.discard(key)

    def stash_verdict(self, out: StatusOut) -> None:
        """Stash the post-job verdict for every attached event stream
        (or the last polling peer when no stream is attached); kept
        until the next job starts or the validity window expires."""
        with self._lock:
            self._verdict = out
            self._verdict_until = time.monotonic() + self.VERDICT_VALID_S
            self._verdict_streams = set(self._streams)
            self._verdict_peer = None if self._streams else self._poll_peer

    def take_verdict(self, peer: object | None) -> StatusOut | None:
        """Deliver the post-job verdict to an attached stream (once per
        stream, keeping it for sibling tabs until the job changes or the
        window expires) or to the polling peer (once-only)."""
        if peer is None:
            return None
        asker = tuple(peer) if isinstance(peer, (list, tuple)) else peer
        with self._lock:
            if (self._verdict is None
                    or time.monotonic() > self._verdict_until):
                return None
            if asker in self._verdict_streams:
                self._verdict_streams.discard(asker)
                return self._verdict
            if self._verdict_peer is not None:
                if asker == self._verdict_peer:
                    self._verdict_peer = None
                    return self._verdict
                self._verdict_peer = None
            return None


def _utcnow() -> str:
    import datetime
    return datetime.datetime.now(
        tz=datetime.timezone.utc).isoformat(timespec="seconds")


def _status_out(recorded, current, repos_now: dict[str, Path],
                roll: verdicts.Verdicts) -> StatusOut:
    """The /status answer over a rolled verdict — one construction
    shared by the route (a fresh hash) and the post-job derivation
    (the rebuild's own result), so the two can never disagree."""
    return StatusOut(
        status="drift" if any((roll.new, roll.changed, roll.removed))
        else "current",
        build_corpus_state=state.manifest_sha256(recorded)[:8],
        current_corpus_state=state.manifest_sha256(current)[:8],
        build_sources=len(recorded),
        build_by_kind=state.count_by_kind(recorded),
        repos_present=roll.repos_present,
        repos_root=(str(repos_now[floor.ITER_REPO].parent)
                    if floor.ITER_REPO in repos_now else None),
        legs=[LegOut(name=leg.name, verdict=leg.verdict, new=leg.new,
                     changed=leg.changed, removed=leg.removed,
                     carried_sources=leg.carried_sources)
              for leg in roll.legs],
        drift=DriftOut(new=roll.new, changed=roll.changed,
                       removed=roll.removed),
    )


def _post_job_verdict(db_path: Path,
                      repos: dict[str, Path]) -> StatusOut:
    """The end-of-run verdict derived from the rebuild's own
    result, service-side only.  The build IS a full-content hash of
    the corpus it consumed, so the fresh store manifest doubles as
    the on-disk state: current by construction, legs carried as
    carried, absent as absent.  The immediate after-done check is
    answered from this — no re-hash racing the boundary — and the
    next normal check re-hashes as always (at that point no job
    runs)."""
    recorded = state.read_from_db(db_path)
    if recorded is None:
        # cannot happen past a successful swap; if it ever does, the
        # caller skips the cache and the next check re-hashes
        raise RuntimeError(f"no build manifest in {db_path} after the "
                           "rebuild landed")
    roll = verdicts.leg_verdicts(recorded, recorded, repos)
    return _status_out(recorded, recorded, repos, roll)


def _child_argv(legs: dict[str, Path], build_dir: Path | None,
                final_dir: Path, carry_from: Path, frame_file: Path,
                result_file: Path) -> list[str]:
    """The reindex child command: this same interpreter running the
    child entry module with the EXACT legs the service resolved (so
    the child builds precisely what the drift gate measured).  Tests
    substitute a stub child here - the child's wire protocol is what
    the stub-driven tests pin; the real child is exercised end to end
    by the rebuild and byte-identity tests."""
    argv = [sys.executable, "-m", "askthedocs.reindexjob",
            "--final-dir", str(final_dir),
            "--carry-from", str(carry_from),
            "--frame-file", str(frame_file),
            "--result-file", str(result_file)]
    if build_dir is not None:
        argv += ["--build-dir", str(build_dir)]
    for name, path in legs.items():
        argv += ["--leg", f"{name}={path}"]
    return argv


def _run_reindex(job: _ReindexJob, db_path: Path,
                 repos: dict[str, Path], gate: _CorpusGate) -> None:
    """The supervision body: spawn the rebuild as a DEDICATED
    CHILD PYTHON PROCESS - its own interpreter, its own GIL, so the
    service's routes and the freshness hash never share one with the
    indexer - and watch it land.  The child runs the SAME
    display-driven driver the CLI runs (the atomic swap stays inside
    the driver exactly as the CLI performs it) and streams its frames
    to the frame file; GET /reindex serves them under the unchanged
    wire contract.  The gate brackets the child's lifetime: hashes
    refuse while it lives; on success the end-of-run verdict is
    stashed from the swapped-in manifest BEFORE the job reports done,
    so the client's after-done check can never land between the swap
    and the stash.  If this service dies mid-child, the child finishes
    its swap alone (deterministic and atomic, harmless); a child that
    is killed leaves at most a temporary folder and a staging file,
    and the next build sweeps them (a staging file whose process is
    gone, a temporary folder older than a day)."""
    store_dir = db_path.parent
    frame_file = store_dir / ".reindex-frame.json"
    result_file = store_dir / ".reindex-result.json"
    child_out = store_dir / ".reindex-child.out"
    child_err = store_dir / ".reindex-child.err"
    settled = False
    released = False

    def _release() -> None:
        nonlocal released
        if not released:
            gate.release_job()
            released = True

    try:
        # an empty frame for the first poll; writing it also resets
        # whatever an earlier job (or an earlier service generation) left.
        # The result record of an earlier run goes with it: a child that
        # writes no record (a kill, a crash at start) is then reported by
        # its exit code, never by the failure of the run before
        write_json_atomic(frame_file, [])
        try:
            result_file.unlink()
        except OSError:
            pass
        with open(child_out, "wb") as out_f, \
                open(child_err, "wb") as err_f:
            child = subprocess.Popen(
                _child_argv(
                    repos, None,
                    store_dir, db_path, frame_file, result_file),
                stdout=out_f, stderr=err_f, stdin=subprocess.DEVNULL)
        returncode = child.wait()  # blocks here and reaps: no zombie, ever
        record: dict | None = None
        try:
            record = json.loads(result_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            record = None
        stream_error = (record or {}).get("stream_error")
        if stream_error:
            # the child's display thread died during the build (a home
            # that fills): the modal froze, the log says why
            _log.warning("%s", stream_error)
        ok = returncode == 0 and record is not None and bool(record.get("ok"))
        message: str | None = None
        child_tail = ""
        if not ok:
            # the child's own failure report when it managed one; else the
            # exit code plus whatever it printed (a hard kill, a startup
            # crash - the capture display writes nothing to the stream, so
            # anything here is diagnostic gold on the failure path)
            err_tail = ""
            out_tail = ""
            try:
                err_tail = child_err.read_text(
                    encoding="utf-8", errors="replace").strip()
            except OSError:
                pass
            try:
                out_tail = child_out.read_text(
                    encoding="utf-8", errors="replace").strip()
            except OSError:
                pass
            if record is not None and not record.get("ok"):
                message = record.get("error")
            if not message:
                message = (f"the rebuild process exited with code "
                           f"{returncode}"
                           + (f": {err_tail[-1500:]}" if err_tail else ""))
            parts = [p for p in (err_tail, out_tail) if p]
            if parts:
                child_tail = "\n".join(parts)[-1500:]
        _release()
        if ok:
            # the build landed and swapped: hand the boundary check its
            # answer from the rebuild itself BEFORE the job reports done
            # (diagnostic only on failure - the job has succeeded
            # regardless); the captured logs are cleaned in finally
            try:
                gate.stash_verdict(_post_job_verdict(db_path, repos))
            except Exception:  # noqa: BLE001
                _log.warning("post-job freshness verdict unavailable; the "
                             "next check re-hashes", exc_info=True)
            job.finish(record or {})
            settled = True
            update_notice = (record or {}).get("update_notice")
            if update_notice:
                _log.info("%s", update_notice)
        else:
            _log.error("rebuild failed: %s", message)
            if child_tail:
                _log.warning("rebuild child output: %s", child_tail)
            job.fail(str(message))
            settled = True
    except OSError as exc:
        _release()
        if not settled:
            msg = f"the rebuild process could not start: {exc}"
            _log.error("rebuild failed: %s", msg)
            job.fail(msg)
            settled = True
    except Exception as exc:  # noqa: BLE001
        _release()
        if not settled:
            msg = f"the rebuild failed: {exc}"
            _log.error("rebuild failed: %s", msg)
            job.fail(msg)
            settled = True
    finally:
        for log_file in (child_out, child_err):
            try:
                log_file.unlink(missing_ok=True)
            except OSError:
                pass
        _release()


# -------------------------------------------- the events stream
# The progress modal runs on PUSH, not on POLL:
# the page opens ONE long-lived Server-Sent Events stream instead of
# asking GET /reindex every 2 s.  This stream adds NO second state
# machine: the job slot and the child's frame file stay the single
# source of truth (the same file the poll reads), and the stream is a
# tailer that DIFFS the frame - a flat list of display lines, ~1.6 KB,
# rewritten about once a second - and pushes what changed.  The
# indexation triplet (driver / child / store) is untouched by this
# endpoint's existence; GET /reindex keeps its poll shape beside it.

# how often the stream samples the job slot and the frame file
# (seconds): the child writes frames at 1 Hz, so sampling four times
# per frame catches every change with headroom, and one sample is a
# ~1.6 KB read + parse, so an idle stream costs effectively nothing
_EVENT_POLL_S = 0.25

# an attached-but-idle stream's comment cadence (seconds): proof of
# liveness for proxies and the browser at zero payload cost - SSE
# comment lines never reach the page's JavaScript
_EVENT_KEEPALIVE_S = 20.0


def _sse(event: str, payload: dict) -> str:
    """One Server-Sent Events message: a named event plus ONE data
    line.  The JSON is compact and newline-free, so the blank line is
    the event boundary, exactly as the browser's EventSource parses."""
    return (f"event: {event}\n"
            f"data: {json.dumps(payload, separators=(',', ':'))}\n\n")


def _frame_delta(old: list[str], new: list[str]) -> dict:
    """The positional line diff between two frames: every index whose
    text changed, plus the new length (a shorter frame drops its tail
    by implication; a longer one carries every new line in the change
    set), so the client's line state is always fully determined.  The
    frame is a flat list of display lines - 'what changed' is exactly
    this positional diff and nothing more (the anti-goal: no
    second display model in the service)."""
    changes = [{"i": i, "text": text}
               for i, (was, text) in enumerate(zip(old, new))
               if was != text]
    changes += [{"i": i, "text": text}
                for i, text in enumerate(new[len(old):], start=len(old))]
    return {"length": len(new), "lines": changes}


async def _reindex_event_stream(request: Request,
                                application: FastAPI
                                ) -> asyncio.AsyncGenerator[str, None]:
    """The push stream's body: sample the job slot, emit state and
    frame changes as events, close on the terminal.  Event vocabulary:

    - ``snapshot`` - the full job state in the GET /reindex shape
      (status, started_at, drifted legs, the WHOLE frame): on connect,
      and again on every job-slot transition, so a stream idling since
      page load announces a job started anywhere (a second tab, the
      same one) without any broadcast bookkeeping;
    - ``delta`` - the frame's changed lines while a job runs, at most
      one per frame the child wrote (one per second by construction -
      dense stages batch into counter updates inside single lines,
      never per-file events);
    - ``done``/``failed`` - the terminal: the settled job state plus,
      when THIS stream was attached during the job, the post-job
      freshness verdict (each attached stream receives it on its
      terminal event; later reconnects never replay it).

    After the terminal the stream CLOSES.  A connection arriving at a
    settled slot - the browser's automatic reconnect, a page that
    slept through the job - answers with the same terminal event once
    more, idempotent, and closes again: a finished job can never be
    resurrected by a reconnect.  An idle slot (no job ever claimed in
    this process) holds the stream open on keepalive comments until
    one starts.  Client disconnects end the generator by cancellation;
    the only thing held is the watcher claim, which the exit path
    releases."""
    job: _ReindexJob = application.state.reindex
    gate: _CorpusGate = application.state.gate
    stream_token = object()
    last_status: str | None = None
    last_frame: list[str] = []
    last_keepalive = time.monotonic()
    try:
        while True:
            # the server is stopping: end the stream now, whatever
            # caused the stop (a stop request, an interrupt from the
            # keyboard, a signal, the idle stop). An open stream holds
            # its connection and would keep the process alive
            server = getattr(application.state, "server", None)
            if server is not None and server.should_exit:
                return
            gate.note_stream(stream_token)
            frame = await asyncio.to_thread(job.read_frame)
            out = job.out(frame=frame)
            if out.status != last_status:
                if out.status in ("done", "failed"):
                    # terminal: settle with the summary and, when this
                    # stream watched the job, the verdict - then close
                    # for good
                    payload = jsonable_encoder(out)
                    payload["verdict"] = jsonable_encoder(
                        gate.take_verdict(stream_token))
                    yield _sse(out.status, payload)
                    return
                yield _sse("snapshot", jsonable_encoder(out))
                last_status = out.status
                last_frame = out.frame
            elif out.frame != last_frame:
                yield _sse("delta", _frame_delta(last_frame, out.frame))
                last_frame = out.frame
            now = time.monotonic()
            if now - last_keepalive >= _EVENT_KEEPALIVE_S:
                yield ": keepalive\n\n"
                last_keepalive = now
            await asyncio.sleep(_EVENT_POLL_S)
    finally:
        # the stream ended (terminal sent, client gone, or cancelled):
        # remove this stream's registration
        gate.end_stream(stream_token)


def create_app(db_path: Path | None = None,
               repos: dict[str, Path] | None = None,
               static_dir: Path | None = None,
               *, ign: bytes | None = None,
               idle_timeout: float | None = None,
               record_path: Path | None = None,
               start_tag: str | None = None,
               port: int | None = None) -> FastAPI:
    """Build the service over one chunk store.

    ``db_path`` defaults to the discovery ladder — ``ASKTHEDOCS_DB``
    (env, honored verbatim), then the ``./askthedocs-db/`` launch-dir
    artifact, then the index home (the per-user share by default;
    ``--home`` / ``ASKTHEDOCS_HOME`` moves it wholesale); when
    nothing resolves the app is
    still built with the store marked MISSING (importing this module
    never crashes) and every data route answers 503 carrying the
    ladder's placements message.  ``repos`` defaults to the sibling
    reference repos (only /status walks them, read-only).
    ``static_dir`` defaults to ``ASKTHEDOCS_STATIC`` (env) and mounts
    a built web client at ``/`` (API routes keep precedence).

    ``ign`` is this run's secret; None draws a new one.
    ``idle_timeout`` is the number of seconds without use after which
    the service stops itself (None takes the default of
    :mod:`askthedocs.runtime`, zero switches the stop off).
    ``record_path`` and ``start_tag`` are given when the service was
    started through its entry point: the record at that path carries
    that tag, the service watches it for a replacement by a later
    start, and it removes the record when it stops. Tests inject
    whichever of these they need.
    """
    db_missing: str | None = None
    if db_path is None:
        try:
            db_path = locate.resolve_db()
        except (FileNotFoundError, locate.StoreValidationError,
                floor.FloorError) as exc:
            db_missing = str(exc)
            _log.warning(
                "no chunk store found: every data route answers 503 "
                "until one is placed:\n%s", db_missing)
    if static_dir is None:
        env_static = os.environ.get(STATIC_ENV)
        static_dir = Path(env_static) if env_static else None
    application = FastAPI(
        title="askthedocs service",
        version=__version__,
        lifespan=_lifespan,
        docs_url=None,
        redoc_url=None,
        description=("Search the SOLPS-ITER documentation corpus with "
                     "citations: manual sections, dated changelog "
                     "entries, b2mn.dat switches and the implementing "
                     "Fortran units, one ranked result. Thin "
                     "wrappers over askthedocs.api: the CLI, MCP tools, web "
                     "index and this service share one implementation. "
                     "Every route that carries index content or state "
                     "answers only a request that proves itself with "
                     "the ign of this run, in a header or through the "
                     "session cookie (see askthedocs.runtime)."),
        responses={401: {"model": ErrorResponse,
                         "description": "The request proved nothing: "
                         "no ign of this service in the header and no "
                         "cookie of this service"}},
    )
    application.state.db_path = Path(db_path) if db_path is not None else None
    application.state.db_missing = db_missing  # placements message or None
    application.state.repos = repos  # None → the discovery ladder at call
    # the reindex job — one slot per service, double-trigger
    # safe; the one endpoint that changes state, and it answers only
    # a request that proved itself (see require_ign below).  Its child
    # streams display frames beside the store (the frame file is
    # per-store, so two services on two stores never cross frames)
    application.state.reindex = _ReindexJob()
    if application.state.db_path is not None:
        application.state.reindex.frame_file = (
            application.state.db_path.parent / ".reindex-frame.json")
    # Mutual exclusion of corpus-wide operations (the /status
    # hash, the POST drift gate, the rebuild job) + the post-job
    # verdict cache — see _CorpusGate
    application.state.gate = _CorpusGate()
    # this run's secrets, and what the entry point adds when it starts
    # the service: the record it wrote, how the service stops itself,
    # and the server whose stop flag the event streams watch. The last
    # two are None in an application built by hand, as the tests do.
    session = _Session(ign, idle_timeout, port=port)
    application.state.session = session
    application.state.record_path = record_path
    application.state.start_tag = start_tag
    application.state.stop = None
    application.state.server = None
    application.state.run_startup_verdict = False
    application.state.startup_verdict_db = None

    async def require_ign(request: Request) -> None:
        """Refuse, with the reason, any request that proved nothing.
        This runs before the route's own work, so a refused request
        starts no job and runs no corpus hash. An accepted request
        counts as use for the idle stop, except the event stream: an
        open tab holds that connection without the user doing
        anything."""
        if _proof(request, session) is None:
            raise HTTPException(status_code=401,
                                detail=_refusal_detail(request, session.port),
                                headers=_CHALLENGE)
        if request.url.path != EVENTS_PATH:
            session.last_use = time.monotonic()

    # Two routers. ``arrival`` holds the one open route: the browser's
    # first arrival, which carries the ign and no index content.
    # ``protected`` holds every route that carries index content or
    # state; a new route of that kind belongs on it.
    arrival = APIRouter()
    protected = APIRouter(dependencies=[Depends(require_ign)])

    @arrival.get("/", include_in_schema=False)
    def arrive(request: Request,
               ign: str | None = Query(
                   default=None,
                   description="the ign of this service, as askthedocs "
                               "open puts it in the address")) -> Response:
        """The browser's first arrival. ``askthedocs open`` opens the
        page address with the ign in the query string. A valid ign
        sets the session cookie and sends the browser on to the same
        address without the ign, so the address bar is clean. A wrong
        ign is refused and sets no cookie. No ign serves the page as
        usual: the page files are open."""
        if ign is None:
            index = (static_dir / "index.html"
                     if static_dir is not None else None)
            if index is None or not index.is_file():
                raise HTTPException(
                    status_code=404,
                    detail="this service carries no web client, so "
                           "there is no page at this address")
            return FileResponse(index)
        try:
            sent = bytes.fromhex(ign)
        except ValueError:
            sent = b""
        if not hmac.compare_digest(sent, session.ign):
            raise HTTPException(
                status_code=401,
                detail="the ign in the address does not match this "
                       "service. It was drawn when this service "
                       "started, so an address from before a restart "
                       "is not valid. Run `askthedocs open`: it opens "
                       "the page with the current ign.")
        session.last_use = time.monotonic()
        clean = request.url.path
        rest = [(key, value) for key, value in
                request.query_params.multi_items()
                if key != runtime.IGN_PARAM]
        if rest:
            clean += "?" + urlencode(rest)
        response = RedirectResponse(url=clean, status_code=307)
        # hidden from page scripts, and sent by the browser to this
        # site only. No "secure" flag: the address is plain HTTP.
        response.set_cookie(_cookie_name(request, session.port),
                            session.cookie,
                            httponly=True, samesite="strict", path="/")
        if application.state.start_tag:
            folder = (application.state.record_path.parent
                      if application.state.record_path is not None
                      else locate.user_share())
            runtime.remove_redirect(application.state.start_tag,
                                    folder=folder)
        return response

    application.include_router(arrival)

    @protected.get("/search", response_model=SearchOut,
                     responses={400: {"model": ErrorResponse},
                                503: {"model": ErrorResponse}},
                     summary="Ranked search with citations")
    def search(q: str = Query(description="search terms; full FTS5 syntax "
                                          "allowed (phrases, OR, term*)",
                              min_length=1),
               limit: int = Query(default=api.DEFAULT_LIMIT, ge=1,
                                  le=MAX_LIMIT,
                                  description="max hits returned"),
               cluster: str | None = Query(
                   default=None,
                   description="restrict to one cluster (fortran_source, "
                               "source_switch, …)"),
               typeahead: bool = Query(
                   default=False,
                   description="Answer a TYPING state: the exact "
                               "tier keeps committed order and ranking, "
                               "and completion hits (words extending the "
                               "unfinished last word, >= 3 chars) ride "
                               "below it flagged completion=true")) -> SearchOut:
        """The library's ranked answer as JSON: same ranking (bm25 +
        the phrase tier for plain multi-term queries), same
        highlighted snippets as ``askthedocs search``; typeahead=true
        (appends the flagged completion tier below the exact
        tier without touching the committed order."""
        try:
            if typeahead:
                result = api.typeahead(q, db_path=application.state.db_path,
                                       limit=limit, cluster=cluster)
                completions_total = result.completions_total
            else:
                result = api.search(q, db_path=application.state.db_path,
                                    limit=limit, cluster=cluster)
                completions_total = 0
        except (FileNotFoundError, locate.StoreValidationError,
                floor.FloorError) as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except sqlite3.OperationalError as exc:
            raise HTTPException(status_code=400,
                                detail=f"query failed: {exc}") from exc
        return SearchOut(
            query=result.query, total=result.total,
            completions_total=completions_total,
            facets=[FacetOut(cluster=f.cluster, count=f.count)
                    for f in result.facets],
            sources=result.sources,
            did_you_mean=result.did_you_mean,
            completions=[CompletionOut(word=w, count=n, adjacent=a)
                         for w, n, a in result.completions],
            separate_terms=[SeparateTermOut(term=t, count=n)
                            for t, n in result.separate_terms],
            absent_legs=result.absent_legs,
            hits=[SearchHitOut(
                chunk_id=h.chunk_id, source=h.source, cluster=h.cluster,
                section=h.section, page=h.page, snippet=h.snippet,
                rank=h.rank,
                matched_terms=[MatchedTermOut(term=m.term, n=m.n)
                               for m in h.matched_terms],
                score=h.score,
                phrase_hit=h.phrase_hit,
                identity=h.identity,
                completion=h.completion) for h in result.hits],
        )

    @protected.get("/chunk/{chunk_id}", response_model=ChunkOut,
                     responses={404: {"model": ErrorResponse},
                                503: {"model": ErrorResponse}},
                     summary="One chunk in full, with provenance")
    def chunk(chunk_id: str = PathParam(
            description="chunk ID from a search hit")) -> ChunkOut:
        """The full text behind a hit: what a citation resolves to."""
        try:
            full = api.get(chunk_id, db_path=application.state.db_path)
        except (FileNotFoundError, locate.StoreValidationError,
                floor.FloorError) as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        if full is None:
            raise HTTPException(status_code=404,
                                detail=f"no chunk with id {chunk_id}")
        return ChunkOut(chunk_id=full.chunk_id, source=full.source,
                        cluster=full.cluster, section=full.section,
                        page=full.page, text=full.text)

    @protected.get("/status", response_model=StatusOut,
                     responses={409: {"model": StatusOut},
                                503: {"model": ErrorResponse}},
                     summary="Index staleness")
    def status(request: Request) -> StatusOut:
        """Re-hash the corpus and diff it against the build manifest
        stored in the DB, rolled up to per-leg verdicts:
        200 current (carried legs allowed: informational, never
        drift), 409 drift (curl --fail gate), 503 nothing to compare.
        With no repositories on disk (container/consumer profile) the
        answer is every leg carried, repos_present 0: the old
        refusal guarded against phantom "all removed" drift, which
        the verdict model cannot produce: an absent leg's sources
        read carried by definition.

        The ordering rule (the rebuild itself now runs as a dedicated
        CHILD PROCESS): the check arriving right after a rebuild
        landed is answered from that rebuild's own result (current by
        construction, instant, never a hash racing the boundary:
        served to the connection that polled the job and to attached
        event streams, so a reloaded page's first check re-hashes as
        always); a check arriving while a rebuild runs answers the
        named 503 (a mid-run verdict would describe a store the landing
        job is about to replace); every other check re-hashes, single-flight
        (concurrent callers share the one in-flight hash). A file
        that vanishes while the check runs counts as removed. A file
        that cannot be read is a 503 that names it."""
        db = _require_db(application)
        gate: _CorpusGate = application.state.gate
        cached = gate.take_verdict(request.client)
        if cached is not None:
            return cached
        if gate.job_running():
            raise HTTPException(
                status_code=503,
                detail="a rebuild is running; freshness is re-checked "
                       "when it lands")
        repos_now = _require_repos(application)
        try:
            current = gate.hash(lambda: state.current_inputs(repos_now))
        except _JobRunning as exc:
            # a job claimed the corpus between the check above and
            # the hash start — the same named refusal
            raise HTTPException(
                status_code=503,
                detail="a rebuild is running; freshness is re-checked "
                       "when it lands") from exc
        except state.UnreadableSource as exc:
            # a corpus file is there and cannot be read: named, never
            # a 500. A file that vanished under the check raises
            # nothing: it is among the removed ones of the verdict.
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        # the manifest is read AFTER the hash: a rebuild may have
        # swapped the store while the hash ran, and pairing the fresh
        # disk state with the fresh manifest keeps the two sides of
        # the diff from straddling the swap
        recorded = state.read_from_db(db)
        if recorded is None:
            raise HTTPException(
                status_code=503,
                detail=f"no build manifest in {db}; run "
                       "`askthedocs setup` first")
        roll = verdicts.leg_verdicts(recorded, current, repos_now)
        out = _status_out(recorded, current, repos_now, roll)
        if out.status == "drift":
            return JSONResponse(status_code=409,
                                content=jsonable_encoder(out))
        return out

    @protected.post("/reindex", response_model=ReindexOut,
                      status_code=202,
                      responses={409: {"model": ErrorResponse},
                                 503: {"model": ErrorResponse}},
                      summary="Rebuild the index now (the carried or "
                              "forced rebuild)")
    def reindex_start(request: Request, force: bool = Query(
            default=False,
            description="rebuild even when the index is current (the "
                        "fresh-index force path; the confirmation "
                        "dialog carries the honesty, the gate lives "
                        "here)")) -> ReindexOut:
        """the reindex control behind the confirmation
        dialog.  Without *force* requires at least one DRIFTED on-disk
        leg (carried legs are information, never a reason to rebuild);
        force=true rebuilds a current index too.  Spawns the shared
        display-driven pipeline as a DEDICATED CHILD PROCESS building
        into a temporary store that swaps in ATOMICALLY ON SUCCESS
        ONLY: search keeps answering from the current index throughout,
        and the indexer never shares this process (its own interpreter,
        its own GIL; a crash on a pathological document fails the job
        alone).  202 started, 409 nothing-actionable or a job
        already running, 503 no store to rebuild from.

        The non-force drift gate re-hash is a corpus-wide
        operation like any other — it shares the single-flight hash
        (a concurrent /status and this gate run ONE hash between
        them) and refuses while a job runs; once the job is claimed
        the corpus is the job's until the child lands (see
        _run_reindex) — the POST answer stays the instant 202 either
        way.

        A request that proved itself with the cookie needs a second
        value. The browser sends the cookie to every port of this
        computer, so a page served from another port can make it send
        a request here. That page cannot read this service's answers,
        so it never learns the second value: the page key, delivered
        in the body of the session answer. A request with the ign in
        the header needs no second value."""
        if _proof(request, session) == "cookie":
            key = request.headers.get(PAGE_KEY_HEADER)
            if key is None or not hmac.compare_digest(
                    key.encode("utf-8"),
                    session.page_key.encode("ascii")):
                raise HTTPException(
                    status_code=403,
                    detail="this rebuild request came with the session "
                           "cookie but without the page key in the "
                           "X-Askthedocs-Page-Key header. Only the page "
                           "this service serves can carry it. Run "
                           "`askthedocs open` and rebuild from the tab "
                           "it opens.")
        db = _require_db(application)
        recorded = state.read_from_db(db)
        if recorded is None:
            raise HTTPException(
                status_code=503,
                detail=f"no build manifest in {db}; nothing to "
                       "rebuild from")
        repos_now = _require_repos(application)
        gate: _CorpusGate = application.state.gate
        drifted: list[str] = []
        if not force:
            # the drift gate re-hashes the corpus (seconds): only the
            # non-force path needs its verdict, so the force path
            # starts the job immediately (the web force flow opens
            # the progress window on this answer)
            try:
                current = gate.hash(
                    lambda: state.current_inputs(repos_now))
            except _JobRunning as exc:
                raise HTTPException(
                    status_code=409,
                    detail="a rebuild is already running") from exc
            except state.UnreadableSource as exc:
                # the gate cannot judge the corpus: named, never a
                # 500. A forced rebuild does not come through here.
                raise HTTPException(status_code=503, detail=str(exc)) from exc
            roll = verdicts.leg_verdicts(recorded, current, repos_now)
            if not roll.drifted_legs:
                raise HTTPException(
                    status_code=409,
                    detail="index is current: no on-disk leg drifted; "
                           "carried legs are information, not drift "
                           "(clone a leg to make it refreshable; "
                           "force=true rebuilds anyway)")
            drifted = roll.drifted_legs
        job = application.state.reindex
        if not job.begin(drifted):
            raise HTTPException(
                status_code=409,
                detail="a rebuild is already running")
        gate.claim_job()
        # the confirm's own connection counts as the polling page's
        # (the done-branch check may ride it if no GET poll follows)
        gate.note_poll(request.client)
        threading.Thread(
            target=_run_reindex, args=(job, db, repos_now, gate),
            daemon=True, name="askthedocs-reindex").start()
        return job.out()

    @protected.get("/reindex", response_model=ReindexOut,
                     summary="Reindex job state")
    def reindex_state(request: Request) -> ReindexOut:
        """What the confirmation dialog polls while a rebuild runs:
        status, duration when finished, the drift consumed, the
        carried legs, or the named failure: the served store never
        changes except on success.  Every poll also notes its
        connection so the done-branch freshness check that follows the
        final poll can read the post-job verdict (attached event streams
        each receive it on their terminal event; see _CorpusGate)."""
        _require_db(application)
        application.state.gate.note_poll(request.client)
        return application.state.reindex.out()

    @protected.get("/reindex/events",
                     response_class=StreamingResponse,
                     summary="Reindex job events (the push stream)")
    async def reindex_events(request: Request) -> StreamingResponse:
        """The push replacement for the poll: one Server-Sent
        Events stream per page carries the whole job lifecycle - a
        snapshot on connect (reopen mid-job, a page refresh and a
        second tab all adopt the running job), the frame deltas while
        it runs, and one terminal event with the summary and the
        post-job verdict before the stream closes; an idle slot holds
        the stream open on keepalive comments until a job starts.  GET
        /reindex keeps its poll shape untouched beside it
        (compatibility plus the wire tests); this endpoint reads the
        same frame file and adds nothing to the indexation path
        (driver / child / store stay byte-untouched).  Hand-rolled
        over the framework's streaming response: zero new
        dependencies (the ceiling doctrine)."""
        _require_db(application)
        return StreamingResponse(
            _reindex_event_stream(request, application),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache",
                     "X-Accel-Buffering": "no"})

    @protected.get("/session", response_model=SessionOut,
                   summary="This service, for a command that reads the record")
    def session_info(request: Request) -> SessionOut:
        """The instance check. A command that found the runtime record
        sends the record's ign and trusts the record only when this
        answers 200: a dead service, another program on the same
        port, and a refused connection all fail here. The answer needs
        no store, so a service without an index is recognized too. It
        also hands the page the second value for its rebuild requests;
        that value travels only in this body."""
        return SessionOut(
            pid=os.getpid(), started_at=session.started_at,
            page_key=(session.page_key
                      if _proof(request, session) == "cookie" else None))

    @protected.post("/shutdown", status_code=202,
                    response_model=ShutdownOut,
                    summary="Stop this service")
    def shutdown_service(request: Request) -> ShutdownOut:
        """Answer first, then stop the service the clean way: the same
        path as an interrupt from the keyboard, with the record
        removed and every event stream ended. The ign must come in the
        header. A cookie is never enough, so no browser page can stop
        the service. The ``stop`` command and ``open --restart`` call
        this; they send no signal."""
        if _proof(request, session) != "ign":
            raise HTTPException(
                status_code=401,
                detail="the stop needs the ign in the X-Askthedocs-Ign "
                       "header. A cookie is never enough.",
                headers=_CHALLENGE)
        if application.state.stop is None:
            raise HTTPException(
                status_code=500,
                detail="this service cannot stop itself: it was not "
                       "started through its own entry point. Stop it by "
                       f"hand. Its process number is {os.getpid()}")
        application.state.stop()
        return ShutdownOut()

    @protected.get("/corpus", response_model=CorpusOut,
                     responses={503: {"model": ErrorResponse}},
                     summary="Indexed corpus: build time and repositories")
    def corpus_info() -> CorpusOut:
        """What the landing's corpus line and repository modal show:
        when this store was built and every repository it holds, each
        with the commit the corpus scan pinned and its chunk count.
        Commits come from the build summary beside the store; without
        one (a store bundled alone) they are honestly absent, and the
        repositories are derived from the store's own sources."""
        import datetime as _dt
        import json as _json
        db = _require_db(application)
        if not db.is_file():
            raise HTTPException(status_code=503,
                                detail=f"chunk store not found: {db}")
        built_at = _dt.datetime.fromtimestamp(
            db.stat().st_mtime, tz=_dt.timezone.utc).isoformat()
        summary_path = db.parent / "build_summary.json"
        heads: dict[str, str] = {}
        no_unit_paths: list[str] = []
        pointers: dict[str, str] = {}
        if summary_path.is_file():
            try:
                summary_json = _json.loads(
                    summary_path.read_text(encoding="utf-8"))
                heads = dict(summary_json.get("repo_heads") or {})
                no_unit_paths = list(
                    summary_json.get("fortran", {})
                    .get("no_unit_files", []) or [])
                pointers = dict(
                    summary_json.get("submodule_pointers") or {})
            except (ValueError, OSError):
                heads = {}  # honest absence, not a 500
        if heads:
            names = sorted(heads, key=lambda n: (-len(n), n))
        else:
            conn = _connect_ro(db)
            try:
                names = sorted({r[0] for r in conn.execute(
                    "SELECT DISTINCT substr(source, 1, "
                    "instr(source, '/') - 1) FROM chunks "
                    "WHERE instr(source, '/') > 0")})
            finally:
                conn.close()
        conn = _connect_ro(db)
        try:
            # one grouped read (~158 sources); each source attributes
            # to the MOST SPECIFIC key it starts with — a submodule
            # source counts for the submodule, never again for its
            # parent (the naive LIKE double-counts)
            per_source = dict(conn.execute(
                "SELECT source, COUNT(*) FROM chunks GROUP BY source"))
        finally:
            conn.close()
        keys = sorted(heads or {n: "" for n in names},
                      key=lambda n: -len(n))

        # module-level rows. The modal mirrors the repository
        # tree: every directory under a repo's modules/ that the build
        # TOUCHED (a pinned submodule head, indexed chunks, or a
        # manifest input — so zero-chunk modules still appear) becomes
        # its own row; submodules keep their own commit, plain
        # directories carry the PARENT's pinned commit (the revision
        # that governs their code) and the client links them into the
        # parent repo at that commit and path.  The parent's row shows
        # only its DIRECT chunks — nothing double-counts.
        conn = _connect_ro(db)
        try:
            # immediate module directory only: modules/<name>/…
            manifest_modules = {
                "SOLPS-ITER/" + "/".join(p.split("/")[:2])
                for (p,) in conn.execute(
                    "SELECT DISTINCT path FROM build_manifest "
                    "WHERE repo = 'SOLPS-ITER' AND path LIKE 'modules/%'")
                if len(p.split("/")) >= 2}
        finally:
            conn.close()
        # walked-but-skipped mains also name their module (Sonnet-light:
        # both files are recorded no-unit skips — the row shows 0 with
        # the boundary visible).  adas appears from NO artifact: the
        # build never touches it (pointer module, no Fortran, no docs).
        manifest_modules |= {
            "SOLPS-ITER/" + "/".join(p.split("/")[:2])
            for p in no_unit_paths
            if p.startswith("modules/") and len(p.split("/")) >= 2}
        chunk_modules = {"/".join(s.split("/")[:3]) for s in per_source
                         if s.startswith("SOLPS-ITER/modules/")}
        head_modules = {h for h in heads
                        if h.startswith("SOLPS-ITER/modules/")}
        for child in (manifest_modules | chunk_modules | head_modules):
            parent = child.split("/")[0]
            if child not in heads and parent in heads:
                # plain directory: the parent's commit governs it
                keys.append(child)
                keys.sort(key=lambda n: -len(n))

        def owner(source: str) -> str | None:
            for key in keys:
                if source == key or source.startswith(key + "/"):
                    return key
            return None

        counts: dict[str, int] = {}
        leftovers: dict[str, int] = {}
        for source, n in per_source.items():
            key = owner(source)
            if key is not None:
                counts[key] = counts.get(key, 0) + n
            else:
                # not under any pinned repository — e.g. the
                # synthesized b2mn.dat switch-inventory source: it is
                # part of the corpus, shown under its own name with
                # the commit honestly absent
                leftovers[source] = leftovers.get(source, 0) + n

        def commit_for(name: str) -> str | None:
            if name in heads:
                return heads[name]
            parent = name.split("/")[0]
            return heads.get(parent)

        # every derived module row appears even at 0 chunks: the
        # boundary stays visible (Sonnet-light: both files are
        # recorded no-unit skips). Submodule pointers the corpus
        # never scanned list too: pinned at their gitlink commit,
        # LINKLESS when no public repository exists (adas answers
        # 404, measured 2026-10-21), they join the sorted set so
        # each takes its place inside its parent's block, never
        # appended at the bottom
        linkless = {n for n in pointers if n not in heads}
        row_names = (set(counts) | {k for k in keys if "/modules/" in k}
                     | set(heads) | set(pointers))

        def row(name: str) -> CorpusRepoOut:
            commit = (heads.get(name) or pointers.get(name)
                      or commit_for(name))
            return CorpusRepoOut(name=name, commit=commit,
                                 chunks=counts.get(name, 0),
                                 linkable=name not in linkless)

        repos = [row(name) for name in sorted(row_names)]
        repos += [CorpusRepoOut(name=name, commit=None, chunks=n)
                  for name, n in sorted(leftovers.items())]
        return CorpusOut(built_at=built_at, repos=repos)

    # every route that carries index content or state, behind the one
    # check (see require_ign)
    application.include_router(protected)

    # optional web-client mount — AFTER the API routes so
    # /search, /chunk and /status keep precedence; html=True serves
    # index.html at "/".  Mounts are not part of the OpenAPI schema,
    # so /openapi.json still documents exactly the API routes.
    if static_dir is not None:
        application.mount("/", StaticFiles(directory=str(static_dir),
                                           html=True), name="web")

    return application


# The application object, for anything that asks this module for
# ``app`` by name.  It is built at the first use and then kept, so a
# process builds one application however many times it asks; importing
# the module builds none and prints nothing.  A service is started by
# ``askthedocs open`` or by ``python -m askthedocs.service``: those
# choose the port, write the record, and know how to stop.  Started
# any other way, the service refuses every request that carries index
# content or state, because nobody can learn its ign.
_app_lock = threading.Lock()


def __getattr__(name: str) -> FastAPI:
    if name != "app":
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    with _app_lock:
        if "app" not in globals():
            globals()["app"] = create_app()
        return globals()["app"]


def main(argv: list[str] | None = None) -> int:
    """Entry point of ``python -m askthedocs.service``: choose the
    port, write the record, and serve until a stop. Returns the
    process's exit code: 0 after a clean stop, 1 when the service
    could not start, 3 when the server gave up during its start."""
    import argparse

    import uvicorn

    ap = argparse.ArgumentParser(
        prog="askthedocs.service",
        description="The askthedocs web service on the chunk store. "
                    "The usual way to start it is `askthedocs open`.")
    ap.add_argument("--db", type=Path, default=None,
                    help="chunk store to serve (default: the read "
                         "order: ASKTHEDOCS_DB env, the "
                         "./askthedocs-db/ launch-dir artifact, the "
                         "index home, ~/.local/share/askthedocs/ unless "
                         "ASKTHEDOCS_HOME moves it)")
    ap.add_argument("--static", type=Path, default=None,
                    help="optional web-client directory to mount "
                         "at / (a built client; default: ASKTHEDOCS_STATIC "
                         "env or API routes only)")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=runtime.DEFAULT_PORT,
                    help="first port to try (default: 18400). When "
                         "another program holds it, the next one is "
                         "taken, and the start says so")
    ap.add_argument("--idle-timeout", type=float,
                    default=runtime.DEFAULT_IDLE_TIMEOUT, metavar="SECONDS",
                    help="stop after this many seconds without a request "
                         "the user caused (default: 14400, four hours); "
                         "0 never stops")
    args = ap.parse_args(argv)
    if args.idle_timeout < 0:
        print("askthedocs service: --idle-timeout must be 0 or more",
              file=sys.stderr)
        return 1

    # 1. the port. Binding is the test, so the port that was bound is
    # the port served.
    try:
        sock = runtime.bind_port(args.host, args.port)
    except (runtime.PortsTaken, OSError) as exc:
        print(f"askthedocs service: {exc}", file=sys.stderr)
        return 1
    port = sock.getsockname()[1]
    if args.port != 0 and port != args.port:
        # port 0 asks the system for any free port: nobody held it, so
        # there is nothing to report. The next line names the port.
        print(f"PORT {args.port} IS TAKEN. This service serves on "
              f"{port} instead.", flush=True)

    # 2. the record, before the first request. It tells `askthedocs
    # open` and `askthedocs stop` where this service is and what its
    # ign is. Without it the service is of no use, so it refuses to
    # start.
    ign = runtime.new_secret()
    start_tag = (os.environ.get(runtime.START_TAG_ENV)
                 or runtime.new_secret(16).hex())
    record = {"address": args.host, "port": port, "pid": os.getpid(),
              "hostname": socket.gethostname(),
              "ign": ign.hex(), "start_tag": start_tag,
              "started_at": _utcnow()}
    path = runtime.record_path()
    try:
        runtime.write_record(path, record)
    except OSError as exc:
        sock.close()
        print(f"askthedocs service: the runtime record cannot be "
              f"written ({path}): {exc}. The record tells `askthedocs "
              f"open` and `askthedocs stop` where this service is, so "
              f"the service does not start.", file=sys.stderr)
        return 1

    server = None
    application = None
    try:
        application = create_app(args.db, static_dir=args.static, ign=ign,
                                 idle_timeout=args.idle_timeout,
                                 record_path=path, start_tag=start_tag,
                                 port=port)
        application.state.startup_verdict_db = args.db
        application.state.run_startup_verdict = True
        server = uvicorn.Server(uvicorn.Config(
            application, log_level="info", log_config=_log_config(),
            # the backstop: a request still in flight at a stop may take
            # seconds on a slow file system (a freshness check does), and
            # a shorter limit cuts it and writes an error to the log
            timeout_graceful_shutdown=10))
        application.state.server = server
        application.state.stop = lambda: setattr(server, "should_exit", True)
        url = runtime.base_url(record)
        print(f"askthedocs service: {url}", flush=True)
        if not os.environ.get(runtime.START_TAG_ENV):
            # started by hand: the person at the terminal is the only one
            # who can open the page, so the address with the ign is theirs
            print(f"open this address in a browser: "
                  f"{url}?{runtime.IGN_PARAM}={record['ign']}", flush=True)
        # 3. serve on the bound socket until the server stops
        server.run(sockets=[sock])
    except KeyboardInterrupt:
        # Ctrl+C: the server has already stopped cleanly; the
        # interrupt is raised again on the way out and ends here
        pass
    finally:
        # the server's own shutdown step removes the record; this is
        # the same removal for a start that failed on the way
        try:
            sock.close()
        except OSError:
            pass
        already_attempted = (
            application is not None
            and getattr(application.state, "record_cleanup_attempted", False)
        )
        runtime.remove_record(path, start_tag, quiet=already_attempted)
        runtime.remove_redirect(start_tag, folder=path.parent)
    return 0 if (server is not None and server.started) else 3


def _startup_verdict(db_path: Path | None) -> None:
    """one freshness line at server start: current / drifted
    with counts / skipped (repos absent).  Diagnostic only: a broken
    or missing store, or a slow disk, must never block the boot."""
    from askthedocs import locate
    try:
        try:
            db = locate.resolve_db(db_path)  # explicit --db honored
        except FileNotFoundError:
            print("corpus freshness: skipped (no index yet)", flush=True)
            return
        recorded = state.read_from_db(db)
        if recorded is None:
            print("corpus freshness: unknown; no build manifest in the "
                  "store", flush=True)
            return
        try:
            report = floor.check_floor(share=locate.index_home())
        except floor.FloorError:
            print("corpus freshness: skipped (no SOLPS-ITER checkout "
                  "found); the index is complete as built; every leg "
                  "is carried", flush=True)
            return
        repos = {floor.ITER_REPO: report.iter_path}
        for name in floor.OPTIONAL_REPOS:
            repos[name] = report.root / name
        try:
            current = state.current_inputs(repos)
        except state.UnreadableSource as exc:
            print(f"corpus freshness: {exc}", flush=True)
            return
        roll = verdicts.leg_verdicts(recorded, current, repos)
        print(f"corpus freshness: {roll.summary()}", flush=True)
    except Exception as exc:  # noqa: BLE001 — the boot must survive
        print(f"corpus freshness: skipped ({exc})", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
