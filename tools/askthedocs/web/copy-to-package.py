#!/usr/bin/env python3
"""Vendor fresh web-client build output into the askthedocs package.

Run this AFTER the build step (the full recipe, ending with this
call, is in BUILD-CERT.txt beside this script). The toolchain writes
web/build; the package ships src/askthedocs/web. This script mirrors
the former into the latter so the two can never drift apart silently:

  * every file in the build is copied over (directories made as needed)
  * files left over from earlier builds are deleted from the package
  * the finished copy is read back and compared byte for byte; the
    first mismatching file is named and the script exits non-zero
  * the tree digest of the packaged copy is printed, ready to record
    in BUILD-CERT.txt

It never runs the toolchain itself and never touches anything outside
the two directories. Optional arguments override them (used by the
test suite):
    copy-to-package.py [SOURCE] [TARGET]
"""
from __future__ import annotations

import hashlib
import shutil
import sys
from pathlib import Path

WEB = Path(__file__).resolve().parent            # .../askthedocs/web
BUILD = WEB / "build"
PACKAGE = WEB.parent / "src" / "askthedocs" / "web"


def tree_digest(root: Path) -> str:
    """The BUILD-CERT digest: sha256 over the sorted manifest lines
    "<relpath>  <sha256>" of every file under root, truncated to 16
    hex characters."""
    lines = []
    for p in sorted(root.rglob("*")):
        if p.is_file():
            rel = p.relative_to(root).as_posix()
            lines.append(f"{rel}  {hashlib.sha256(p.read_bytes()).hexdigest()}")
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()[:16]


def mirror(source: Path, target: Path) -> None:
    """Copy every file from source into target; delete target files
    that source no longer carries; drop directories emptied by that."""
    for src in sorted(source.rglob("*")):
        if src.is_file():
            dst = target / src.relative_to(source)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
    for old in sorted(target.rglob("*"), reverse=True):
        if old.is_file() and not (source / old.relative_to(target)).is_file():
            old.unlink()
        elif old.is_dir() and not any(old.iterdir()):
            old.rmdir()


def verify(source: Path, target: Path) -> str | None:
    """The first relative path whose two copies differ (a file present
    on only one side counts); None when the copy is exact."""
    src_files = {p.relative_to(source).as_posix(): p
                 for p in source.rglob("*") if p.is_file()}
    dst_files = {p.relative_to(target).as_posix(): p
                 for p in target.rglob("*") if p.is_file()}
    for rel in sorted(set(src_files) | set(dst_files)):
        if rel not in src_files or rel not in dst_files:
            return rel
        if src_files[rel].read_bytes() != dst_files[rel].read_bytes():
            return rel
    return None


def main(argv: list[str]) -> int:
    source = Path(argv[1]) if len(argv) > 1 else BUILD
    target = Path(argv[2]) if len(argv) > 2 else PACKAGE
    if not (source / "index.html").is_file():
        print("no fresh build under the source directory. Run the build"
              " commands from BUILD-CERT.txt first", file=sys.stderr)
        return 2
    if not target.is_dir():
        print(f"the package web directory is missing: {target}",
              file=sys.stderr)
        return 2
    mirror(source, target)
    bad = verify(source, target)
    if bad is not None:
        print(f"the packaged copy does not match the build: {bad}",
              file=sys.stderr)
        return 1
    print("packaged copy matches the build, file for file")
    print(f"tree digest (record in BUILD-CERT.txt): "
          f"{tree_digest(target)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
