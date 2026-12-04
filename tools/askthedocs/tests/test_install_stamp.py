"""The install-stamp machinery: one notice per new commit, build acts
only, never a nag on day one.

The twin module is byte-identical with solps_reader's copy; the gate
test below fails the suite when one copy changes without the other.
Git-less checkouts (the synthetic fixtures) stand the mechanism down,
so the notice tests wrap a real repository around them."""

from __future__ import annotations

import subprocess
from pathlib import Path

from askthedocs import stamp
from askthedocs.setup import run_setup

REMEDY = "re-run .venv/bin/pip install 'tools/askthedocs[web,mcp]'"
TWIN = (Path(__file__).resolve().parents[2] / "solps-reader" / "src"
        / "solps_reader" / "stamp.py")
MINE = Path(__file__).resolve().parents[1] / "src" / "askthedocs" / "stamp.py"


# ------------------------------------------------------------- the twin gate

def test_the_twin_module_is_byte_identical():
    """Both copies are read from the checkout, never from an installed
    one: an install made before a change to one twin would hide it."""
    if not TWIN.is_file():
        import pytest
        pytest.skip("the sibling package is not beside this one")
    assert MINE.read_bytes() == TWIN.read_bytes(), (
        "the install-stamp twins diverged: change both or neither")


# ------------------------------------------------------------ the git helper

def _git(cwd: Path, *cmd: str) -> None:
    subprocess.run(["git", "-C", str(cwd), *cmd], check=True,
                   capture_output=True)


def _git_init(d: Path) -> None:
    _git(d, "init", "-q")
    _git(d, "config", "user.email", "t@example.invalid")
    _git(d, "config", "user.name", "t")
    _git(d, "add", "-A")
    _git(d, "commit", "-qm", "initial")


def _git_commit(d: Path, name: str) -> None:
    (d / f"note-{name}.txt").write_text(name, encoding="utf-8")
    _git(d, "add", "-A")
    _git(d, "commit", "-qm", name)


# ------------------------------------------------------------- the semantics

def test_read_head_answers_a_repository_and_stands_down_elsewhere(
        tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "f.txt").write_text("x", encoding="utf-8")
    _git_init(repo)
    head = stamp.read_head(repo)
    assert head and all(c in "0123456789abcdef" for c in head)
    plain = tmp_path / "plain"
    plain.mkdir()
    assert stamp.read_head(plain) is None
    assert stamp.read_head(None) is None


def test_first_check_records_silently(tmp_path):
    # day one is never nagged: a pull between install and first build
    # is absorbed into the first stamp
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "f.txt").write_text("x", encoding="utf-8")
    _git_init(repo)
    share = tmp_path / "share"
    assert stamp.check_and_notice(repo, share, remedy=REMEDY) is None
    assert stamp.recorded_commit(share) == stamp.read_head(repo)


def test_notice_once_per_commit_then_quiet(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "f.txt").write_text("x", encoding="utf-8")
    _git_init(repo)
    share = tmp_path / "share"
    head1 = stamp.read_head(repo)
    stamp.check_and_notice(repo, share, remedy=REMEDY)

    _git_commit(repo, "second")
    head2 = stamp.read_head(repo)
    notice = stamp.check_and_notice(repo, share, remedy=REMEDY)
    assert notice is not None
    # the line says what was seen (the checkout moved) and names the
    # command for the case it cannot tell apart; it never blames the
    # install, which may be current
    assert notice == (f"notice: the checkout moved from {head1} to {head2} "
                      "since the last build; if you pulled without "
                      f"re-installing, {REMEDY}")
    # quiet on the next build, loud again on a genuinely new commit
    assert stamp.check_and_notice(repo, share, remedy=REMEDY) is None
    _git_commit(repo, "third")
    assert stamp.check_and_notice(repo, share, remedy=REMEDY) is not None
    assert stamp.check_and_notice(repo, share, remedy=REMEDY) is None


def test_gitless_checkout_writes_nothing(tmp_path):
    plain = tmp_path / "plain"
    plain.mkdir()
    share = tmp_path / "share"
    assert stamp.check_and_notice(plain, share, remedy=REMEDY) is None
    assert not share.exists()


def test_run_setup_notices_once_on_the_freshness_path(
        indexable_checkout, tmp_path, monkeypatch, capsys):
    # the freshness re-run is a build act: the notice fires there too,
    # once per new commit, after the verdict block
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    share = fake_home / ".local" / "share" / "askthedocs"
    monkeypatch.setattr(Path, "home", lambda: fake_home)
    iter_dir = indexable_checkout / "SOLPS-ITER"
    _git_init(iter_dir)

    code = run_setup(iter_dir, share=share)
    out = capsys.readouterr().out
    assert code == 0
    assert "notice:" not in out          # day one: silent

    _git_commit(iter_dir, "second")
    code = run_setup(iter_dir, share=share)
    out = capsys.readouterr().out
    assert code == 0
    assert "freshness" in out            # the freshness path ran
    assert "notice: the checkout moved from" in out
    assert "'tools/askthedocs[web,mcp]'" in out

    code = run_setup(iter_dir, share=share)
    out = capsys.readouterr().out
    assert code == 0
    assert "notice:" not in out          # once per commit, no repeat


def test_version_line_names_the_recorded_commit(tmp_path):
    from askthedocs import __version__, cli, locate
    try:
        locate.set_index_home(tmp_path)
        plain = cli._version_line()
        assert plain == f"askthedocs {__version__}"
        assert "checkout" not in plain
        (tmp_path / stamp.STAMP_NAME).write_text(
            "abc1234\n", encoding="utf-8")
        line = cli._version_line()
        assert "last index build from checkout abc1234" in line
    finally:
        locate.set_index_home(None)


def test_the_remedy_names_the_pip_beside_the_interpreter_in_use(
        monkeypatch, tmp_path):
    import sys
    from askthedocs import setup as setup_mod
    # an environment with another name than the README's: the command
    # that exists there, by its full path
    elsewhere = tmp_path / "envs" / "ask" / "bin" / "python"
    monkeypatch.setattr(sys, "executable", str(elsewhere))
    assert setup_mod.install_remedy().startswith(
        f"re-run {elsewhere.with_name('pip')} install ")
    # the clone's own environment, the checkout named: the README's
    # spelling (as before this change)
    checkout = tmp_path / "SOLPS-ITER"
    monkeypatch.setattr(sys, "executable",
                        str(checkout / ".venv" / "bin" / "python"))
    assert setup_mod.install_remedy(checkout).startswith(
        "re-run .venv/bin/pip install ")


def test_the_pip_command_is_relative_inside_the_checkout_and_full_outside(
        monkeypatch, tmp_path):
    import sys
    from askthedocs import setup as setup_mod
    checkout = tmp_path / "SOLPS-ITER"
    monkeypatch.setattr(sys, "executable",
                        str(checkout / ".venv" / "bin" / "python"))
    assert setup_mod.pip_command(checkout) == ".venv/bin/pip"
    # the same interpreter without a checkout to name it from
    assert setup_mod.pip_command(None) == str(
        (checkout / ".venv" / "bin" / "pip"))
    elsewhere = tmp_path / "envs" / "ask" / "bin" / "python"
    monkeypatch.setattr(sys, "executable", str(elsewhere))
    assert setup_mod.pip_command(checkout) == str(elsewhere.with_name("pip"))
    # paths with spaces are shell-quoted, and a real interpreter with no
    # pip beside it falls back to `<python> -m pip`
    spaced = tmp_path / "my group" / "venv" / "bin" / "python"
    spaced.parent.mkdir(parents=True)
    spaced.write_text("", encoding="utf-8")
    (spaced.parent / "pip").write_text("", encoding="utf-8")
    monkeypatch.setattr(sys, "executable", str(spaced))
    cmd = setup_mod.pip_command(None)
    assert cmd.startswith("'") and cmd.endswith("'")
    assert str(spaced.with_name("pip")) in cmd
    (spaced.parent / "pip").unlink()
    cmd_no_pip = setup_mod.pip_command(None)
    assert cmd_no_pip.endswith(" -m pip")
    assert str(spaced) in cmd_no_pip


def test_install_remedy_reflects_installed_extras(monkeypatch):
    import importlib.util
    from askthedocs import setup as setup_mod

    for present, expected in (
        (set(), "tools/askthedocs from"),
        ({"fastapi"}, "'tools/askthedocs[web]' from"),
        ({"mcp"}, "'tools/askthedocs[mcp]' from"),
        ({"fastapi", "mcp"}, "'tools/askthedocs[web,mcp]' from"),
    ):
        monkeypatch.setattr(
            importlib.util, "find_spec",
            lambda name, p=present: object() if name in p else None,
        )
        got = setup_mod.install_remedy()
        assert expected in got, f"present={present}: got {got!r}"


def test_web_rebuild_surfaces_update_notice_in_result_frame_and_service_log(
        indexable_checkout, tmp_path, monkeypatch, caplog):
    import json
    import logging
    from askthedocs import floor, service

    fake_home = tmp_path / "home"
    fake_home.mkdir()
    share = fake_home / ".local" / "share" / "askthedocs"
    monkeypatch.setattr(Path, "home", lambda: fake_home)
    iter_dir = indexable_checkout / "SOLPS-ITER"
    _git_init(iter_dir)

    assert run_setup(iter_dir, share=share) == 0
    _git_commit(iter_dir, "second")

    db_path = share / "askthedocs.db"
    repos = {floor.ITER_REPO: iter_dir}
    job = service._ReindexJob()
    gate = service._CorpusGate()
    assert job.begin(["SOLPS-ITER"])
    gate.claim_job()
    job.frame_file = share / ".reindex-frame.json"
    with caplog.at_level(logging.INFO, logger="askthedocs.service"):
        service._run_reindex(job, db_path, repos, gate)

    out = job.out()
    assert out.status == "done", out.error
    assert out.update_notice is not None
    assert "notice: the checkout moved from" in out.update_notice
    assert any("notice: the checkout moved from" in ln
               for ln in out.frame)
    record = json.loads((share / ".reindex-result.json").read_text(encoding="utf-8"))
    assert record["update_notice"] == out.update_notice
    assert any("notice: the checkout moved from" in r.getMessage()
               for r in caplog.records)

