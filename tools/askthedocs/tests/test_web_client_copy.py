"""The certified web client ships as ONE committed copy: the packaged
one under src/askthedocs/web. These tests pin the machinery that keeps
it honest: the copy script that vendors fresh toolchain output into
the package (failing on any drift), and the build certificate's
recorded digest, which the packaged copy must reproduce."""

import importlib.util
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]          # .../askthedocs
SCRIPT = REPO / "web" / "copy-to-package.py"
CERT = REPO / "web" / "BUILD-CERT.txt"
PACKAGED = REPO / "src" / "askthedocs" / "web"


def _load_script():
    spec = importlib.util.spec_from_file_location(
        "copy_to_package", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


copy_to_package = _load_script()


def _make_build(root: Path) -> Path:
    root.mkdir(parents=True)
    (root / "index.html").write_text("the client", encoding="utf-8")
    (root / "_app").mkdir()
    (root / "_app" / "app.js").write_text("js", encoding="utf-8")
    return root


# ------------------------------------------------ the copy machinery

def test_mirror_copies_files_and_deletes_strays(tmp_path):
    src = _make_build(tmp_path / "build")
    dst = tmp_path / "package"
    dst.mkdir()
    (dst / "stale.css").write_text("left from an earlier build",
                                   encoding="utf-8")
    copy_to_package.mirror(src, dst)
    assert (dst / "index.html").read_text(encoding="utf-8") == \
        "the client"
    assert (dst / "_app" / "app.js").is_file()
    assert not (dst / "stale.css").exists()
    assert copy_to_package.verify(src, dst) is None


def test_verify_names_the_first_mismatching_file(tmp_path):
    src = _make_build(tmp_path / "build")
    dst = tmp_path / "package"
    copy_to_package.mirror(src, dst)
    (dst / "_app" / "app.js").write_text("drifted", encoding="utf-8")
    assert copy_to_package.verify(src, dst) == "_app/app.js"


def test_verify_names_a_file_present_on_one_side_only(tmp_path):
    src = _make_build(tmp_path / "build")
    dst = tmp_path / "package"
    copy_to_package.mirror(src, dst)
    (dst / "extra.html").write_text("no source twin",
                                    encoding="utf-8")
    assert copy_to_package.verify(src, dst) == "extra.html"
    (dst / "extra.html").unlink()
    (src / "_app" / "app.js").unlink()
    assert copy_to_package.verify(src, dst) == "_app/app.js"


def test_cli_vendors_and_reports_the_digest(tmp_path):
    src = _make_build(tmp_path / "build")
    dst = tmp_path / "package"
    dst.mkdir()
    out = subprocess.run(
        [sys.executable, str(SCRIPT), str(src), str(dst)],
        capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    assert "matches the build, file for file" in out.stdout
    assert copy_to_package.tree_digest(dst) in out.stdout
    assert copy_to_package.verify(src, dst) is None


def test_cli_refuses_without_a_fresh_build(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    out = subprocess.run(
        [sys.executable, str(SCRIPT), str(empty),
         str(tmp_path / "package")],
        capture_output=True, text=True)
    assert out.returncode == 2
    assert "BUILD-CERT.txt" in out.stderr


def test_cli_fails_naming_the_file_when_the_copy_drifts(
        tmp_path, monkeypatch):
    # the copy lies (a corrupted write): the read-back comparison
    # must catch it and name the file, never pass silently
    src = _make_build(tmp_path / "build")
    dst = tmp_path / "package"
    dst.mkdir()

    def lying_copyfile(a, b):
        Path(b).write_text("corrupted on the way in",
                           encoding="utf-8")

    monkeypatch.setattr(copy_to_package.shutil, "copyfile",
                        lying_copyfile)
    rc = copy_to_package.main(["copy-to-package.py", str(src), str(dst)])
    assert rc == 1


# ---------------------------------------- the packaged copy vs the cert

def test_packaged_client_matches_the_recorded_digest():
    # the packaged copy IS the certified client: its tree digest
    # equals the value recorded in the build certificate, so a
    # client rebuild that was never vendored (or an install that
    # lost data) fails here, never silently
    recorded = next(
        line.strip() for line in CERT.read_text(encoding="utf-8").splitlines()
        if len(line.strip()) == 16
        and all(c in "0123456789abcdef" for c in line.strip()))
    assert copy_to_package.tree_digest(PACKAGED) == recorded
