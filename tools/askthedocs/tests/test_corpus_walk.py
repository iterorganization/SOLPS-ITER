"""The corpus walk's scope: which folders it prunes and which it keeps.

The quick starts make the Python environment at the clone root, inside
the main repository. Installed packages carry files with a document's
extension (a readme, a license text, toolbar icons as PDF), and those
are not documentation: the walk prunes any environment's folder, known
by the marker every environment holds, whatever its name. The two older
prunes are pinned here too: the git folder and the runs folder. The
marker question is asked of every folder, and where the scan may not
look, the answer is no."""

from __future__ import annotations

from pathlib import Path

from askthedocs import corpus
from tests.conftest import needs_unreadable_files


def _touch(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x", encoding="utf-8")


def _walk(repo: Path) -> list[str]:
    return [rel for _, rel, _ in corpus.walk_sources({"SOLPS-ITER": repo})]


def test_the_git_folder_and_the_runs_folder_are_pruned(tmp_path: Path) -> None:
    repo = tmp_path / "SOLPS-ITER"
    _touch(repo / "doc" / "manual.tex")
    _touch(repo / ".git" / "hooks" / "note.rst")
    _touch(repo / "runs" / "ITER_2275" / "history.log")
    assert _walk(repo) == ["doc/manual.tex"]


def test_a_python_environment_is_pruned_whatever_its_name(tmp_path: Path) -> None:
    repo = tmp_path / "SOLPS-ITER"
    _touch(repo / "doc" / "manual.tex")
    # the quick start's environment, at the clone root
    _touch(repo / ".venv" / "lib" / "python3.14" / "site-packages" / "pip" / "README.rst")
    # the same under another name, and a conda environment
    _touch(repo / "env" / "pyvenv.cfg")
    _touch(repo / "env" / "lib" / "numpy" / "ma" / "README.rst")
    _touch(repo / "miniconda" / "conda-meta" / "history")
    _touch(repo / "miniconda" / "lib" / "matplotlib" / "images" / "home.pdf")
    assert _walk(repo) == ["doc/manual.tex"]


def test_a_documentation_folder_is_kept_even_when_it_looks_installed(
        tmp_path: Path) -> None:
    """A folder is an environment by its marker, not by what it holds."""
    repo = tmp_path / "SOLPS-ITER"
    _touch(repo / "doc" / "venv-notes" / "README.rst")
    _touch(repo / "tools" / "notes" / "install.pdf")
    assert _walk(repo) == ["doc/venv-notes/README.rst",
                           "tools/notes/install.pdf"]


@needs_unreadable_files
def test_a_folder_nobody_may_enter_is_no_environment(tmp_path: Path) -> None:
    """The marker is looked for only where the scan may look: a folder
    nobody may enter is no environment, the walk skips it by itself, and
    the files beside it are still found."""
    repo = tmp_path / "SOLPS-ITER"
    _touch(repo / "doc" / "manual.tex")
    _touch(repo / "doc" / "later" / "notes.rst")
    locked = repo / "modules" / "B2.5" / "src" / "documentation"
    _touch(locked / "b2input.xml")
    locked.chmod(0)
    try:
        assert _walk(repo) == ["doc/manual.tex", "doc/later/notes.rst"]
    finally:
        locked.chmod(0o755)
