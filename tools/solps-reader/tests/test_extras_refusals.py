"""The extras split, proven per face in a simulated minimal install.

The base package (readers + CLI) must import and answer with the MCP
stack entirely absent, and the MCP face must refuse with the named
install remedy, never a traceback.  Absence is simulated by blocking
the name in sys.modules inside a subprocess (find_spec raises on a
blocked name; the guard treats that as absent, which is what a
readers-only install sees for a library that is simply not there)."""

import subprocess
import sys

BLOCK_MCP = "import sys; sys.modules['mcp'] = None"


def _run(code: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-c", code],
                          capture_output=True, text=True)


def test_base_package_imports_with_the_mcp_stack_absent():
    # readers, CLI, catalog machinery: nothing outside the MCP face
    # touches the stack
    p = _run(BLOCK_MCP + "; import solps_reader, solps_reader.cli; "
            "from solps_reader import state, plasma, nc")
    assert p.returncode == 0, p.stderr


def test_mcp_face_refuses_with_the_named_remedy():
    p = _run(BLOCK_MCP + "; import solps_reader.mcp")
    assert p.returncode == 2
    assert "solps-reader[mcp]" in p.stderr
    assert "Traceback" not in p.stderr

def test_the_refusal_names_the_pip_beside_the_interpreter_in_use(tmp_path):
    # the install command a refusal names must exist on this machine:
    # the pip beside the interpreter that runs, by its full path when
    # no checkout is in view (an environment with another name than
    # the README's gets a command of its own)
    import os
    from pathlib import Path
    env = {k: v for k, v in os.environ.items()
           if k not in ("SOLPS_REPOS_ROOT", "SOLPSTOP", "SOLPS_READER_HOME")}
    env["HOME"] = str(tmp_path)
    pip = str(Path(sys.executable).with_name(
        "pip.exe" if os.name == "nt" else "pip"))
    for blocked, module, spec in ((BLOCK_MCP, "solps_reader.mcp", "tools/solps-reader[mcp]"),):
        p = subprocess.run([sys.executable, "-c", blocked + "; import " + module],
                           capture_output=True, text=True, env=env, cwd=tmp_path)
        assert p.returncode == 2, p.stderr
        assert "Traceback" not in p.stderr
        # the full path, also when the environment is named .venv: the
        # line names this install's pip, wherever it stands
        assert f"Install with {pip} install '{spec}'" in p.stderr, p.stderr

