"""The extras split, proven per face in a simulated minimal install.

The base package (index + terminal) must import and answer with the
web and MCP stacks entirely absent; the service and the MCP face must
refuse with their named install remedies, never a traceback; and
`open` must refuse in the terminal BEFORE spawning anything.  Absence
is simulated by blocking the names in sys.modules inside a subprocess
(find_spec raises on a blocked name; the guards treat that as absent,
which is what a base install sees for libraries that are not there)."""

import subprocess
import sys

BLOCK_WEB = ("import sys; sys.modules['fastapi'] = None; "
             "sys.modules['uvicorn'] = None")
BLOCK_MCP = "import sys; sys.modules['mcp'] = None"


def _run(code: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-c", code],
                          capture_output=True, text=True)


def test_base_package_imports_with_both_heavy_stacks_absent():
    # the index build, the CLI, the search engine: nothing outside
    # the two faces touches the heavy stacks
    p = _run(BLOCK_WEB + "; " + BLOCK_MCP +
             "; import askthedocs, askthedocs.cli, askthedocs.setup, "
             "askthedocs.api, askthedocs.launch")
    assert p.returncode == 0, p.stderr


def test_service_refuses_with_the_named_remedy():
    p = _run(BLOCK_WEB + "; import askthedocs.service")
    assert p.returncode == 2
    assert "askthedocs[web]" in p.stderr
    assert "Traceback" not in p.stderr
    p_uv = _run("import sys; sys.modules['uvicorn'] = None; "
                "import askthedocs.service")
    assert p_uv.returncode == 2
    assert "askthedocs[web]" in p_uv.stderr
    assert "Traceback" not in p_uv.stderr


def test_mcp_face_refuses_with_the_named_remedy():
    p = _run(BLOCK_MCP + "; import askthedocs.mcp")
    assert p.returncode == 2
    assert "askthedocs[mcp]" in p.stderr
    assert "Traceback" not in p.stderr


def test_open_refuses_before_spawning_when_web_absent(
        tmp_path, monkeypatch, capsys):
    # the check comes before any start: a base-only install hears the
    # remedy in the terminal immediately, not from a log after a
    # timeout. The home folder of this test holds no record, so no
    # service is running and `open` sets out to start one
    from askthedocs import launch
    spawned = []
    monkeypatch.setattr(launch, "_web_stack_present", lambda: False)
    monkeypatch.setattr(launch, "spawn_service",
                        lambda first_port, host, idle_timeout, start_tag:
                        spawned.append(first_port)
                        or (None, tmp_path / "log", None))
    rc = launch.open_cmd(8990)
    out = capsys.readouterr()
    assert rc == 1
    assert spawned == []          # nothing was spawned
    assert "askthedocs[web]" in out.err

def test_the_refusal_names_the_pip_beside_the_interpreter_in_use(tmp_path):
    # the install command a refusal names must exist on this machine:
    # the pip beside the interpreter that runs, by its full path when
    # no checkout is in view (an environment with another name than
    # the README's gets a command of its own)
    import os
    from pathlib import Path
    env = {k: v for k, v in os.environ.items()
           if k not in ("SOLPS_REPOS_ROOT", "SOLPSTOP", "ASKTHEDOCS_HOME")}
    env["HOME"] = str(tmp_path)
    pip = str(Path(sys.executable).with_name(
        "pip.exe" if os.name == "nt" else "pip"))
    for blocked, module, spec in ((BLOCK_WEB, "askthedocs.service", "tools/askthedocs[web]"),
         (BLOCK_MCP, "askthedocs.mcp", "tools/askthedocs[mcp]")):
        p = subprocess.run([sys.executable, "-c", blocked + "; import " + module],
                           capture_output=True, text=True, env=env, cwd=tmp_path)
        assert p.returncode == 2, p.stderr
        assert "Traceback" not in p.stderr
        # the full path, also when the environment is named .venv: the
        # line names this install's pip, wherever it stands
        assert f"Install with {pip} install '{spec}'" in p.stderr, p.stderr

