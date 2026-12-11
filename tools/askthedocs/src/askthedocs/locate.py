"""Chunk-store discovery and validation — the delivery ladder.

The chunk store (one database + its build manifest) is built locally,
once, by ``askthedocs setup`` from the repositories on the machine;
nothing ships pre-built. Every read face — CLI, service, MCP —
locates it through the SAME fixed ladder, never through
machine-specific knowledge:

1. ``ASKTHEDOCS_DB`` environment variable — explicit override,
   always wins, honored VERBATIM (an absent path is reported by the
   normal open path, never silently swapped);
2. ``./askthedocs-db/askthedocs.db`` — relative to the launch
   directory;
3. the index home: ``~/.local/share/askthedocs/`` by default,
   where ``setup`` writes it (install once, use from anywhere);
   ``--home`` or ``$ASKTHEDOCS_HOME`` moves that whole directory
   (the database, the manifest, and every companion file together)
   to a filesystem with room.

A path handed in EXPLICITLY by the caller bypasses the ladder and the
validation: the caller owns what it points at (the same per-call
discipline as pointing a reader at one file).

Artifact DISCOVERY (steps 2-3) validates what it finds. Identity: the
file must be an askthedocs chunk store (its ``chunks`` /
``chunks_fts`` tables). Provenance: the build manifest
(``build_summary.json`` beside the database) must be present and
carry the schema id this package expects. A candidate that exists but
fails validation raises immediately — a broken artifact in a ladder
slot is reported, never silently skipped in favor of an older copy
further down. When no candidate exists, the failure is loud, lists
every accepted placement, and names ``setup`` as the fix; when the
home is redirected while an index sits unread in the default
location, the refusal names that index too.
"""

from __future__ import annotations

import json
import os
import socket
import sys
from askthedocs import floor
from askthedocs._sqlite import sqlite3
from pathlib import Path

# Environment variable naming the store explicitly (ladder step 1).
DB_ENV = "ASKTHEDOCS_DB"

# Environment variable moving the index home wholesale (ladder step
# 3's directory): the database, the manifest, and every companion
# file travel together.
HOME_ENV = "ASKTHEDOCS_HOME"

# File names of the index the build makes (nothing ships pre-built;
# db + manifest travel together).
DB_NAME = "askthedocs.db"
SUMMARY_NAME = "build_summary.json"

# Schema id of the build manifest this package reads.
BUILD_SCHEMA = "askthedocs-build/2"

# Tables every chunk store carries (identity check).
_STORE_TABLES = frozenset({"chunks", "chunks_fts"})


class StoreValidationError(ValueError):
    """A ladder candidate exists but is not a valid store artifact."""


def user_share() -> Path:
    """Ladder step 3's default: the per-user install-once location
    (where ``setup`` writes the index it builds)."""
    return Path.home() / ".local" / "share" / "askthedocs"


# The per-process override set once per CLI invocation (the --home
# flag); set OR cleared on every call so nothing leaks between
# in-process callers (the reader's set_catalog_root pattern).
_index_home_override: Path | None = None


def set_index_home(path: Path | str | None) -> None:
    """Set or clear this process's index-home override (``--home``)."""
    global _index_home_override
    _index_home_override = (None if path is None
                            else Path(path).expanduser())


def index_home() -> Path:
    """Ladder step 3's directory: the ``--home`` override, then
    ``$ASKTHEDOCS_HOME`` (an empty value counts as unset), then the
    home a redirected ``setup`` RECORDED in the default location,
    then the per-user share.  Everything the index owns derives from
    here.  The recorded rung is what lets a service started from any
    shell find a moved index without the variable (a stale record,
    whose directory no longer exists, falls through to the default)."""
    if _index_home_override is not None:
        return _index_home_override
    env = os.environ.get(HOME_ENV)
    if env:
        return Path(env).expanduser()
    recorded = _recorded_home()
    if recorded is not None:
        return recorded
    return user_share()


# The record a redirected setup leaves in the DEFAULT location: one
# line, the absolute path of the real home.  Setup writes it after a
# successful build into a moved home and clears it when a build lands
# back in the default; every face reads it through index_home() when
# the variable is absent (the service included: a process started
# from a bare shell still finds the index).
HOME_POINTER_NAME = "index-home.txt"


def _recorded_home() -> Path | None:
    """The home a redirected setup recorded, or None.  Valid only
    while the recorded directory exists: a stale record is the
    pre-record behavior (the default share), never a refusal."""
    try:
        first = (user_share() / HOME_POINTER_NAME).read_text(
            encoding="utf-8").splitlines()[0].strip()
    except (OSError, IndexError):
        return None
    if not first:
        return None
    home = Path(first).expanduser()
    state = floor.probe_readable(home, want="dir")
    if state is None:
        raise floor.UnreadablePathError(
            floor.unreadable_path_message(home, "recorded index home")
        )
    return home if state else None


def record_home(home: Path) -> None:
    """Write the moved-home record into the default location (setup,
    after a successful build into a redirected home). If the default
    location is read-only or at quota, print a plain note and continue."""
    home = Path(home).expanduser().resolve()
    share = user_share()
    tmp = share / f"{HOME_POINTER_NAME}.{socket.gethostname()}.{os.getpid()}.tmp"
    try:
        floor.ensure_private_dir(share)
        tmp.write_text(f"{home}\n", encoding="utf-8")
        os.replace(tmp, share / HOME_POINTER_NAME)
    except OSError as exc:
        try:
            tmp.unlink()
        except OSError:
            pass
        print(f"note: could not record index home in {share}: "
              f"{exc.strerror or exc}; export {HOME_ENV}={home} "
              "to use this index from other shells", file=sys.stderr)


def clear_recorded_home() -> None:
    """Remove the moved-home record: a build into the default
    location makes any old record a lie."""
    try:
        (user_share() / HOME_POINTER_NAME).unlink()
    except FileNotFoundError:
        pass
    except OSError as exc:
        print(f"note: could not clear recorded index home in "
              f"{user_share()}: {exc.strerror or exc}", file=sys.stderr)


def index_home_redirected() -> bool:
    """True when the index home is not the per-user default (the
    notices and the orphan note key off this)."""
    return index_home().resolve() != user_share().resolve()


def candidate_paths() -> list[tuple[Path, str]]:
    """The artifact-discovery steps, in resolution order.

    (path, placement description); the environment overrides are NOT
    candidates: ``$ASKTHEDOCS_DB`` is honored verbatim before any
    discovery runs, and ``$ASKTHEDOCS_HOME`` moves step 3's directory
    wholesale.
    """
    return [
        (Path.cwd() / "askthedocs-db" / DB_NAME,
         "./askthedocs-db/ beside your launch directory"),
        (index_home() / DB_NAME,
         "the index home (~/.local/share/askthedocs/ by default; "
         "--home / $ASKTHEDOCS_HOME moves it wholesale)"),
    ]


def validate_store(path: Path) -> str:
    """Validate one store location; return ``"current"`` or raise.

    Raises :class:`FileNotFoundError` when nothing exists at *path*,
    and :class:`StoreValidationError` for a wrong artifact (not a
    chunk store), a missing build manifest (incomplete artifact set),
    or a manifest whose schema id is not what this package reads
    (stale or foreign artifact) — every message names the fix.
    """
    p_state = floor.probe_readable(path, want="file")
    if p_state is None:
        raise floor.UnreadablePathError(
            floor.unreadable_path_message(path, "chunk store"))
    if not p_state:
        raise FileNotFoundError(f"chunk store not found: {path}")
    from askthedocs import store
    try:
        conn = store.open_readonly(path)
        try:
            tables = {
                row[0] for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'")
            }
            if not _STORE_TABLES <= tables:
                raise sqlite3.DatabaseError(
                    "missing the chunks/chunks_fts tables; wrong file in "
                    "the askthedocs-db location?")
            # an FTS5-less SQLite opens the file but cannot touch the
            # search tables: fail HERE, named, not at first query
            conn.execute("SELECT chunk_id FROM chunks_fts LIMIT 1")
        finally:
            conn.close()
    except sqlite3.OperationalError as exc:
        raise StoreValidationError(
            f"this Python's SQLite lacks the FTS5 module ({exc}); the "
            "store needs an SQLite with FTS5. Without any administrator: "
            "on Linux x86_64, on Python 3.14 and older, the wheel "
            "pysqlite3-binary installs automatically with askthedocs (a "
            "complete SQLite). Elsewhere, and on Python 3.15 and newer, "
            "use a Python built with FTS5 (standard python.org installers "
            f"have it). Validation stopped at {path}") from None
    except sqlite3.DatabaseError as exc:
        raise StoreValidationError(
            f"not an askthedocs chunk store: {path} ({exc})") from None
    manifest_path = path.parent / SUMMARY_NAME
    m_state = floor.probe_readable(manifest_path, want="file")
    if m_state is None:
        raise floor.UnreadablePathError(
            floor.unreadable_path_message(manifest_path, "build manifest"))
    if not m_state:
        raise StoreValidationError(
            f"incomplete index artifact: {SUMMARY_NAME} is missing "
            f"beside {path.name}; rebuild the index with "
            "`askthedocs setup --force`")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        raise StoreValidationError(
            f"unreadable build manifest {manifest_path}: {exc}; "
            "rebuild the index with `askthedocs setup --force`") from None
    schema = manifest.get("schema")
    if schema != BUILD_SCHEMA:
        raise StoreValidationError(
            f"wrong or stale index artifact: manifest schema is "
            f"{schema!r}, this askthedocs reads {BUILD_SCHEMA!r}; "
            "rebuild the index with `askthedocs setup --force`")
    return "current"


def resolve_db(explicit: Path | str | None = None) -> Path:
    """Return the chunk-store path per the ladder.

    An explicit *explicit* path, or a set ``ASKTHEDOCS_DB``, wins
    VERBATIM — no discovery, no validation; the caller owns what it
    named (an absent path is used as-is and the normal open path
    reports it, never a silent fallback).  Only when neither is given
    does artifact discovery run: the first existing candidate is
    validated and returned, one that exists but is invalid raises
    immediately (never skipped in favor of an older copy), and no
    candidate at all raises the loud failure listing every accepted
    placement with its copy-paste fix.
    """
    if explicit is not None:
        return Path(explicit)
    env = os.environ.get(DB_ENV)
    if env:
        return Path(env)
    # Step 2: launch-directory candidate (ladder rung; a locked folder here
    # is skipped cleanly so the index home is still checked).
    launch_cand = Path.cwd() / "askthedocs-db" / DB_NAME
    if floor.probe_readable(launch_cand, want="file") is True:
        validate_store(launch_cand)
        return launch_cand
    # Step 3: index home (--home / $ASKTHEDOCS_HOME / recorded / default).
    home = index_home()
    home_db = home / DB_NAME
    home_state = floor.probe_readable(home_db, want="file")
    if home_state is None:
        raise floor.UnreadablePathError(
            floor.unreadable_path_message(home_db, "index home"))
    if home_state:
        validate_store(home_db)
        return home_db
    lines = [
        "no askthedocs index on this machine yet: it is built "
        "locally from the repositories, once, at setup time. "
        "Accepted placements, in resolution order:",
        "",
        f"  1. ${DB_ENV} environment variable: export "
        f"{DB_ENV}=/full/path/to/{DB_NAME}",
        f"  2. ./askthedocs-db/{DB_NAME} beside the directory you "
        "launch from",
    ]
    if index_home_redirected():
        lines.append(
            f"  3. {home / DB_NAME} (the index home, moved by "
            f"--home / ${HOME_ENV})")
        share_db = user_share() / DB_NAME
        if floor.probe_readable(share_db, want="file") is True:
            lines += [
                "",
                f"note: an index exists at {share_db} and is not "
                f"read: the index home points at {home}. Drop the "
                f"redirect (unset {HOME_ENV}, no --home) to read "
                "that index, or move the index directory into "
                "the home.",
            ]
        fix = ("fix: run `askthedocs setup` (it builds into the "
               f"index home {home} while the redirect is active; "
               "it needs a SOLPS-ITER checkout with initialized "
               "submodules)")
    else:
        lines.append(
            f"  3. ~/.local/share/askthedocs/{DB_NAME} (where "
            "setup writes it: install once, use from anywhere)")
        fix = ("fix: run `askthedocs setup` (it needs a SOLPS-ITER "
               "checkout with initialized submodules)")
    lines += ["", fix]
    raise FileNotFoundError("\n".join(lines))
