"""The service's freshness routes: the corpus-universe
question always has an answer. /status and /reindex never crash on a
corpus this service cannot see - they answer the named refusal - and
the deliberate container profile (injected empty) still rolls every
leg carried. They answer too when the corpus changes under a check:
a file that vanishes counts as removed, a file that cannot be read is
named."""

import logging
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from askthedocs import floor, fortran, service, state, store
from tests.conftest import (make_store, needs_unreadable_files,
                            service_client)


def _app_with_store(tmp_path: Path, *, repos) -> TestClient:
    """A service over a synthetic store; *repos* is injected verbatim
    (None = the ladder, {} = the container profile)."""
    db = make_store(tmp_path / "share")
    app = service.create_app(db_path=db, repos=repos)
    return service_client(app)


def test_status_refuses_named_when_corpus_unresolvable(
        tmp_path: Path, monkeypatch):
    client = _app_with_store(tmp_path, repos=None)
    monkeypatch.delenv(floor.REPOS_ENV, raising=False)

    def refuse(*_a, **_k):
        raise floor.FloorError("no SOLPS-ITER checkout found")

    monkeypatch.setattr(floor, "check_floor", refuse)
    res = client.get("/status")
    assert res.status_code == 503          # never a 500
    assert "cannot be found" in res.json()["detail"]
    assert floor.REPOS_ENV in res.json()["detail"]
    assert "setup" in res.json()["detail"]  # the way out is named


def test_reindex_refuses_named_when_corpus_unresolvable(
        tmp_path: Path, monkeypatch):
    client = _app_with_store(tmp_path, repos=None)
    monkeypatch.delenv(floor.REPOS_ENV, raising=False)

    def refuse(*_a, **_k):
        raise floor.FloorError("no SOLPS-ITER checkout found")

    monkeypatch.setattr(floor, "check_floor", refuse)
    res = client.post("/reindex")
    assert res.status_code == 503
    assert "cannot be found" in res.json()["detail"]


def test_status_container_profile_answers_carried(tmp_path: Path):
    # the deliberate empty corpus universe: recorded legs read
    # carried (nothing on disk to drift against), optional legs with
    # nothing recorded read absent (the fourth-leg verdict),
    # repos_present 0 - the designed consumer answer, now reachable
    client = _app_with_store(tmp_path, repos={})
    res = client.get("/status")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "current"
    assert body["repos_present"] == 0
    verdicts = {leg["name"]: leg["verdict"] for leg in body["legs"]}
    assert verdicts == {"SOLPS-ITER": "carried",
                        "SOLPS-GUI": "absent",
                        "SOLPS-Tutorials": "absent"}


def test_current_inputs_tolerates_an_empty_corpus_universe():
    # the crash itself: no SOLPS-ITER key ever raises again
    rows = state.current_inputs({})
    assert rows == []


def test_search_typeahead_answers_never_500(tmp_path: Path):
    # found live: the web typeahead (every keystroke) crashed the
    # service - the shared response builder read a field the typing
    # shape lacked. One card shape now.
    client = _app_with_store(tmp_path, repos=None)
    ok = client.get("/search", params={"q": "drifts", "typeahead": "true"})
    assert ok.status_code == 200
    assert ok.json()["completions_total"] >= 0   # the tier answered
    zero = client.get("/search", params={"q": "zzqqxx",
                                         "typeahead": "true"})
    assert zero.status_code == 200              # never a 500
    body = zero.json()
    assert "absent_legs" in body and isinstance(body["absent_legs"], list)


def test_status_503_names_the_recorded_root_when_the_ladder_refuses(
        tmp_path: Path, monkeypatch):
    # the decay case: the corpus moved or vanished after the build;
    # the refusal names WHERE setup stood, never a guess
    client = _app_with_store(tmp_path, repos=None)
    monkeypatch.delenv(floor.REPOS_ENV, raising=False)

    def refuse(*_a, **_k):
        raise floor.FloorError("no SOLPS-ITER checkout found")

    monkeypatch.setattr(floor, "check_floor", refuse)
    monkeypatch.setattr(floor, "recorded_root",
                        lambda *_a, **_k: Path("/gone/repos-root"))
    res = client.get("/status")
    assert res.status_code == 503
    assert "/gone/repos-root" in res.json()["detail"]
    assert "not there anymore" in res.json()["detail"]


def test_service_follows_the_home_env(tmp_path: Path, monkeypatch):
    # the index home redirect reaches the service process: with
    # $ASKTHEDOCS_HOME pointing at a valid index, the app resolves it
    # through the same ladder and serves it (the isolated home has no
    # index of its own; only the redirected home answers)
    import json
    from askthedocs.locate import BUILD_SCHEMA, SUMMARY_NAME
    scratch = tmp_path / "scratch" / "atd"
    db = make_store(scratch)
    (scratch / SUMMARY_NAME).write_text(
        json.dumps({"schema": BUILD_SCHEMA}), encoding="utf-8")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("ASKTHEDOCS_HOME", str(scratch))
    client = service_client(service.create_app())
    res = client.get("/search", params={"q": "drifts"})
    assert res.status_code == 200
    assert res.json()["total"] >= 1


# ------------------------------------------ a corpus that changes under a check
#
# A pull or a move while a check runs: a file the walk listed is gone
# before it is hashed. The check answers a verdict with that file among
# the removed ones, and nothing is logged as an error.

DOC = "SOLPS-ITER/doc/intro.rst"
CANNOT_READ = ("a corpus file cannot be read: {file} (Permission "
               "denied); freshness cannot be judged until the file is "
               "readable")


def _settled(client: TestClient) -> dict:
    """The rebuild job's record once it has landed."""
    for _ in range(240):
        job = client.get("/reindex").json()
        if job["status"] in ("done", "failed"):
            return job
        time.sleep(0.1)
    raise AssertionError(f"job never settled: {job}")


def test_status_answers_when_a_file_vanishes_under_the_check(
        built, vanish_before_hashing, caplog):
    client, root, _share = built
    vanish_before_hashing(root / DOC)
    with caplog.at_level(logging.ERROR):
        res = client.get("/status")
    assert res.status_code == 409                    # never a 500
    assert res.json()["drift"]["removed"] == [f"corpus {DOC}"]
    assert not caplog.records                        # no error line
    # the file is gone for good: the next check says the same
    again = client.get("/status")
    assert again.status_code == 409
    assert again.json()["drift"]["removed"] == [f"corpus {DOC}"]


def test_a_fortran_file_that_vanishes_counts_as_removed(
        built, vanish_before_hashing):
    client, root, _share = built
    rel = "SOLPS-ITER/scripts/tool.F"
    vanish_before_hashing(root / rel)
    body = client.get("/status").json()
    assert body["drift"]["removed"] == [f"fortran {rel}"]


def test_the_rebuild_gate_answers_when_a_file_vanishes_under_the_check(
        built, vanish_before_hashing):
    client, root, _share = built
    vanish_before_hashing(root / DOC)
    # a removed file is drift, so the gate lets the rebuild start
    res = client.post("/reindex")
    assert res.status_code == 202                    # never a 500
    assert client.get("/status").status_code == 503  # the job holds the corpus
    job = _settled(client)
    assert job["status"] == "done"
    assert job["drifted_legs"] == ["SOLPS-ITER"]


def test_the_fortran_walk_starts_again_when_a_folder_vanishes_under_it(
        built, monkeypatch):
    # a folder of the corpus goes away under the Fortran walk, and
    # the walk raises for a path that is gone: it starts again and
    # lists what is on disk now, so the check still answers
    client, root, _share = built
    real = fortran.walk_paths
    walks: list[int] = []

    def stumbling(iter_repo):
        walks.append(1)
        if len(walks) < 3:
            raise FileNotFoundError(2, "No such file or directory")
        return real(iter_repo)

    monkeypatch.setattr(fortran, "walk_paths", stumbling)
    assert client.get("/status").status_code == 200
    assert len(walks) == 3


def test_a_corpus_that_vanishes_under_every_walk_lets_the_error_out(
        built, monkeypatch):
    client, root, _share = built
    walks: list[int] = []

    def never(iter_repo):
        walks.append(1)
        raise FileNotFoundError(2, "No such file or directory")

    monkeypatch.setattr(fortran, "walk_paths", never)
    with pytest.raises(FileNotFoundError):
        client.get("/status")
    assert len(walks) == state.WALK_ATTEMPTS


# ------------------------------------------ a file that is there and cannot be read
#
# It did not go away, so "removed" would be wrong. Every caller names it.

@needs_unreadable_files
def test_status_names_a_file_that_cannot_be_read(
        built, make_unreadable, caplog):
    client, root, _share = built
    make_unreadable(root / DOC)
    with caplog.at_level(logging.ERROR):
        res = client.get("/status")
    assert res.status_code == 503                    # never a 500
    assert res.json()["detail"] == CANNOT_READ.format(file=DOC)
    assert not caplog.records


@needs_unreadable_files
def test_the_rebuild_gate_names_a_file_that_cannot_be_read(
        built, make_unreadable):
    client, root, _share = built
    make_unreadable(root / DOC)
    res = client.post("/reindex")
    assert res.status_code == 503                    # never a 500
    assert res.json()["detail"] == CANNOT_READ.format(file=DOC)
    assert client.get("/reindex").json()["status"] == "idle"   # nothing began


@needs_unreadable_files
def test_a_switch_file_in_a_folder_nobody_may_enter_is_named(
        built):
    # never "removed": the file is there
    client, root, _share = built
    folder = root / "SOLPS-ITER" / "modules" / "B2.5" / "src" / "documentation"
    folder.chmod(0)
    try:
        res = client.get("/status")
    finally:
        folder.chmod(0o755)
    assert res.status_code == 503
    rel = "SOLPS-ITER/modules/B2.5/src/documentation/b2input.xml"
    assert res.json()["detail"] == CANNOT_READ.format(file=rel)


@needs_unreadable_files
def test_the_verdict_at_a_start_names_a_file_that_cannot_be_read(
        built, make_unreadable, capsys, monkeypatch):
    client, root, share = built
    monkeypatch.setenv(floor.REPOS_ENV, str(root))
    make_unreadable(root / DOC)
    service._startup_verdict(share / "askthedocs.db")
    assert capsys.readouterr().out.strip() == (
        f"corpus freshness: {CANNOT_READ.format(file=DOC)}")


def test_the_verdict_at_a_start_survives_a_file_that_vanishes(
        built, vanish_before_hashing, capsys, monkeypatch):
    client, root, share = built
    monkeypatch.setenv(floor.REPOS_ENV, str(root))
    vanish_before_hashing(root / DOC)
    service._startup_verdict(share / "askthedocs.db")
    out = capsys.readouterr().out
    assert "corpus freshness: drift: 0 new, 0 changed, 1 removed" in out
    assert "skipped" not in out
