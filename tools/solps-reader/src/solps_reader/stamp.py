"""The install-stamp twin (byte-identical in askthedocs and
solps_reader; the suite gates the two copies against each other).

A pip install copies the code, so a checkout that moved ahead of the
install leaves the user running old code with no signal (flat
version numbers cannot tell: weeks of changes ship at one number).
The stamp machinery closes that gap at BUILD acts only - never on
read paths, so scripted and agent-consumed output stays clean:

* every build act records the checkout's current commit (the stamp)
  and, when it announced a new commit, the announced one (the ack);
* a build whose checkout moved past the stamp AND past the ack
  prints ONE notice line naming the exact re-install remedy, then
  updates the ack - later builds stay quiet until a genuinely new
  commit arrives;
* the FIRST build act on a machine records silently (a pull that
  landed between install and first build is absorbed, never nagged);
* a checkout with no git (synthetic trees, exported archives) stands
  the whole mechanism down: no reads, no writes, no notice.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

STAMP_NAME = "install-commit"
ACK_NAME = "install-ack"


def read_head(checkout: Path | str | None) -> str | None:
    """The checkout's short HEAD hash, or None when git cannot answer
    (no repository, no git: the mechanism stands down)."""
    if checkout is None:
        return None
    try:
        p = subprocess.run(
            ["git", "-c", "safe.directory=*", "-C", str(checkout),
             "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if p.returncode != 0:
        return None
    return p.stdout.strip() or None


def _read(path: Path) -> str | None:
    try:
        text = path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return text or None


def check_and_notice(checkout: Path | str | None, stamp_dir: Path,
                     remedy: str) -> str | None:
    """The build-act check: returns the one notice line when the
    checkout moved past both records, else None; always keeps the
    stamp current (a silent no-op on a git-less checkout).  The line
    says what was seen: the checkout moved from the commit of the
    last build to the one now.  It does not know the installed code,
    so it prints once per new commit, also after a re-install, and
    names the install command for the case it cannot tell apart."""
    head = read_head(checkout)
    if head is None:
        return None
    stamp_path = stamp_dir / STAMP_NAME
    ack_path = stamp_dir / ACK_NAME
    prev = _read(stamp_path)
    ack = _read(ack_path)
    notice = None
    if prev is not None and head != prev and head != ack:
        notice = (f"notice: the checkout moved from {prev} to {head} "
                  f"since the last build; if you pulled without "
                  f"re-installing, {remedy}")
        try:
            stamp_dir.mkdir(parents=True, exist_ok=True)
            ack_path.write_text(head + "\n", encoding="utf-8")
        except OSError:
            pass
    try:
        stamp_dir.mkdir(parents=True, exist_ok=True)
        stamp_path.write_text(head + "\n", encoding="utf-8")
    except OSError:
        pass
    return notice


def recorded_commit(stamp_dir: Path) -> str | None:
    """The commit of the last build act, for --version (None = never
    built on this machine)."""
    return _read(stamp_dir / STAMP_NAME)
