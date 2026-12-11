"""First-install setup: the floor gate, the index build, the bar.

One verb, run once after install (and safe to re-run): it checks the
floor, then builds the search index from the repositories on this
machine into the per-user location. The display opens with the
pending list: one line per category and content class (repository
documents, module sources, the switch inventory) with true counts,
each line leaving as its stage settles. The built index never lands
inside a checkout: it lives in the per-user share, found from any
directory, surviving re-clones and moves; the same doctrine places any
fetched bulk later.

Second runs never rebuild silently: an existing index is reported
with its freshness verdict (current, or drifted and on what) and the
explicit rebuild path. ``--force`` is that path; a forced rebuild
carries legs that vanished since the last build (their recorded
sources keep their pinned extraction) and builds into a temporary
location that swaps in only on success.
"""

from __future__ import annotations

import os
import socket
from askthedocs import _sqlite  # the seam module (has_fts5)
from askthedocs._sqlite import sqlite3
from pathlib import Path

from askthedocs import build as build_mod
from askthedocs import corpus, floor, fortran, locate, state, switches, \
    verdicts
from askthedocs.progress import Progress, elapsed_str


def _display(path: Path) -> str:
    """Compact display form: the home directory reads as ``~``."""
    try:
        return "~/" + str(path.relative_to(Path.home()))
    except ValueError:
        return str(path)


def _require_fts5() -> None:
    """The build creates FTS5 tables; refuse before any work when
    neither the stdlib SQLite nor the pip-provided fallback carries
    the extension (the seam module chose the best binding already)."""
    if _sqlite.has_fts5:
        return
    raise SystemExit(
        "error: this Python's SQLite lacks the FTS5 extension; the "
        "index needs an SQLite with FTS5. Without any administrator: "
        "on Linux x86_64, on Python 3.14 and older, the wheel "
        "pysqlite3-binary installs automatically with askthedocs (a "
        "complete SQLite). Elsewhere, and on Python 3.15 and newer, "
        "use a Python built with FTS5 (standard python.org installers "
        "have it). Nothing was built")


def _merge_manifests(parts: list[dict], repos: dict[str, Path]) -> dict:
    """Merge per-leg scans into the manifest ``build`` consumes.

    Byte-equivalent to one ``corpus.scan`` over the same repository
    set: the files list re-sorts to the same (repo, path) order, the
    heads merge disjointly, and the counts recompute from the merged
    files with the same bucketing.
    """
    files = sorted((record for part in parts for record in part["files"]),
                   key=lambda r: (r["repo"], r["path"]))
    counts: dict[str, dict[str, int]] = {}
    for record in files:
        for key in ("cluster", "text_status", "ext"):
            bucket = counts.setdefault(key, {})
            bucket[record[key]] = bucket.get(record[key], 0) + 1
    heads: dict[str, str] = {}
    for part in parts:
        heads.update(part.get("heads") or {})
    return {
        "schema": corpus.SCHEMA,
        "repos": sorted(repos),
        "heads": heads,
        "counts": {
            "files": len(files),
            "per_repo": {
                repo: sum(1 for r in files if r["repo"] == repo)
                for repo in sorted(repos)
            },
            **counts,
        },
        "files": files,
    }


def _freshness_block(db_path: Path, report: floor.FloorReport) -> int:
    """The idempotent second run: verdict, never a silent rebuild."""
    import json

    print(f"index already present: {_display(db_path)}")
    summary_path = db_path.parent / locate.SUMMARY_NAME
    if summary_path.is_file():
        try:
            summary = json.loads(summary_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"  unreadable build manifest {summary_path.name}: {exc}")
            print("an existing index is never rebuilt silently; "
                  "to rebuild: askthedocs setup --force")
            _install_notice(report, db_path.parent)
            return 0
        schema = summary.get("schema") if isinstance(summary, dict) else None
        if schema != locate.BUILD_SCHEMA:
            print(f"  wrong or stale index artifact: manifest schema is "
                  f"{schema!r}, this askthedocs reads "
                  f"{locate.BUILD_SCHEMA!r}")
            print("an existing index is never rebuilt silently; "
                  "to rebuild: askthedocs setup --force")
            _install_notice(report, db_path.parent)
            return 0
    recorded = state.read_from_db(db_path)
    if recorded is None:
        print("  it carries no build manifest (older or foreign "
              "artifact); rebuild it with `askthedocs setup --force`")
        return 0
    # the full known universe, present legs and absent optional legs
    # alike: absent legs surface as "absent: not indexed", recorded
    # legs no longer on disk as carried
    repos = {name: report.root / name
             for name in (floor.ITER_REPO, *floor.OPTIONAL_REPOS)}
    repos[floor.ITER_REPO] = report.iter_path
    try:
        current = state.current_inputs(repos)
    except state.UnreadableSource as exc:
        # a corpus file is there and cannot be read: the index stands
        # as it is, and the line names the file
        print(f"  {exc}")
        print("an existing index is never rebuilt silently; "
              "to rebuild anyway: askthedocs setup --force")
        _install_notice(report, db_path.parent)
        return 0
    roll = verdicts.leg_verdicts(recorded, current, repos)
    print(f"  built from corpus state "
          f"{state.manifest_sha256(recorded)[:8]} "
          f"({len(recorded)} input sources)")
    if any((roll.new, roll.changed, roll.removed)):
        print(f"  freshness: DRIFT: {len(roll.new)} new, "
              f"{len(roll.changed)} changed, {len(roll.removed)} removed")
    else:
        print("  freshness: current (no drift)")
    print("  legs:")
    for leg in roll.legs:
        print(f"    {leg.label()}")
    print("an existing index is never rebuilt silently; "
          "to rebuild anyway: askthedocs setup --force")
    _install_notice(report, db_path.parent)
    return 0


def _pending_entries(doc_counts: dict[str, int],
                     src_totals: dict[str, int],
                     switch_entries: int) -> list[tuple[str, str | None]]:
    """The pending list in the order the work happens, so lines drain
    strictly top to bottom: documents first (in the store's fixed
    byte order - SOLPS-GUI, then SOLPS-ITER with its module
    documents indented, then SOLPS-Tutorials), then the switch
    inventory, then the sources in walk order (the repository's own
    scripts last). Each entry is (rendered line, stage label); the
    label matches the indexing stage that settles it. The excepted
    submodule never drains and sits at the end."""
    def line(label: str, count: int, unit: str, *,
             indent: str = "") -> tuple[str, str]:
        return f"{indent}{label:<28}{count:>6} {unit}", label

    entries: list[tuple[str, str | None]] = []
    if doc_counts.get("SOLPS-GUI"):
        entries.append(line("SOLPS-GUI documents",
                            doc_counts["SOLPS-GUI"], "files"))
    if doc_counts.get("SOLPS-ITER"):
        entries.append(line("SOLPS-ITER documents",
                            doc_counts["SOLPS-ITER"], "files"))
    for mod in sorted(doc_counts):
        if doc_counts[mod] and mod not in ("SOLPS-ITER", "SOLPS-GUI",
                                           "SOLPS-Tutorials"):
            entries.append(line(f"{mod} documents", doc_counts[mod],
                                "files", indent="  "))
    if doc_counts.get("SOLPS-Tutorials"):
        entries.append(line("SOLPS-Tutorials documents",
                            doc_counts["SOLPS-Tutorials"], "files"))
    entries.append(line("B2.5 switch index", switch_entries, "entries"))
    for mod in sorted(src_totals):
        if mod in ("SOLPS-ITER", "scripts"):
            continue
        entries.append(line(f"{mod} fortran source", src_totals[mod],
                            "files"))
    if src_totals.get("scripts"):
        entries.append(line("scripts fortran source",
                            src_totals["scripts"], "files"))
    entries.append((f"{'adas':<28}excepted (non-public)", None))
    return entries


class _DocStages:
    """Drives one INDEXING stage per documentation category as the
    scan walk crosses category boundaries (categories are contiguous
    in walk order). The single visit extracts and chunks each file;
    the file callback names the file, and the stage counter advances
    only when a file is finished (on_file_done ticks the bar)."""

    def __init__(self, bar: Progress, totals: dict[str, int]):
        self._bar = bar
        self._totals = totals
        self._current: str | None = None

    def __call__(self, repo: str, rel: str, size: int) -> None:
        cat = corpus.doc_category(repo, rel)
        if cat != self._current:
            self._bar.end_stage()
            self._bar.begin_stage(f"{cat} documents", verb="scan",
                                  unit="files", total=self._totals[cat],
                                  counts_files=True)
            self._current = cat
        self._bar.current_file(rel, size)

    def close(self) -> None:
        self._bar.end_stage()


def run_index_build(repos: dict[str, Path], *, bar: Progress,
                    build_dir: Path | None = None, final_dir: Path,
                    carry_from: Path | None = None,
                    install_icon: bool = False) -> tuple[dict, Path | None]:
    """The display-driven rebuild shared by the CLI setup verb and
    the service's reindex job: the pending table, the single-visit
    per-leg scan, the build, validation, then atomic swap under the
    "verifying the index" busy line. One sequence of display calls,
    so every face that rebuilds an index shows the same lines (the
    service replays *bar*'s captured frames in the web progress
    modal). When *build_dir* is None, builds SQLite inside a local
    temporary directory (respecting ``$TMPDIR`` so network filesystems
    never see SQLite journal locks), validates the store, copies the
    companions to unique staging files inside *final_dir*, and swaps
    them via ``os.replace``. Any failure leaves the served index
    byte-untouched: a refused replace puts back the files replaced
    before it, and the staging files are removed for a Ctrl-C and for
    SIGTERM alike. Before the work starts, what earlier builds left
    behind is swept (:func:`_sweep_stale`). Returns
    ``(summary, icon_path)``; raises RuntimeError with one
    user-facing sentence when the build did not produce its artifacts
    or when the system stopped it (no room, no right, SQLite): the
    place and the reason, never a traceback (the CLI re-raises it as
    SystemExit)."""
    final_dir = Path(final_dir)
    _sweep_stale(final_dir)
    try:
        with _sigterm_as_exit():
            return _index_build(repos, bar=bar, build_dir=build_dir,
                                final_dir=final_dir,
                                carry_from=carry_from,
                                install_icon=install_icon)
    except build_mod.CarryError as exc:
        raise RuntimeError(f"error: {exc}") from None
    except (OSError, sqlite3.Error) as exc:
        raise RuntimeError(failure_sentence(exc, final_dir)) from None


_COMPANIONS = (locate.DB_NAME, locate.SUMMARY_NAME, "switches.json",
               "corpus.json")
# what a build leaves beside the index while it swaps: the staging copy
# of a companion, then the copy aside of the old file it is about to
# replace; both carry the host and the process that made them
_LEFTOVER_SUFFIXES = (".staging", ".aside")
# a leftover older than this is removed whatever its process does
# (a process number is reused, another host cannot be asked)
_STALE_AFTER_S = 24 * 3600


def _process_alive(host: str, pid: int) -> bool | None:
    """True when the process that made a leftover is alive on THIS
    host; None when it cannot be known (another host, a process of
    another user)."""
    if host != socket.gethostname():
        return None
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return None
    return True


def _sweep_stale(final_dir: Path) -> None:
    """Remove what earlier builds left behind: beside the index, a
    staging file or a copy aside whose process is gone or that is
    older than a day; under ``$TMPDIR``, a temporary build folder
    older than a day (its name carries no process).  Errors are
    ignored: a folder of another user, a file gone meanwhile."""
    import shutil
    import tempfile
    import time
    now = time.time()
    try:
        entries = list(final_dir.iterdir())
    except OSError:
        entries = []
    for path in entries:
        name = path.name
        suffix = next((s for s in _LEFTOVER_SUFFIXES
                       if name.startswith(".") and name.endswith(s)), None)
        if suffix is None:
            continue
        try:
            # .<companion>.<host>.<pid>.<suffix>: strip the known
            # companion prefix on the left and the pid on the right so
            # any host name with dots stays intact
            body, _, pid_s = name[1:-len(suffix)].rpartition(".")
            host = ""
            for companion in _COMPANIONS:
                prefix = f"{companion}."
                if body.startswith(prefix):
                    host = body[len(prefix):]
                    break
            stale = (now - path.stat().st_mtime) > _STALE_AFTER_S
            if not stale and host:
                stale = _process_alive(host, int(pid_s)) is False
            if stale:
                path.unlink()
        except (OSError, ValueError):
            pass
    try:
        folders = list(Path(tempfile.gettempdir()).glob(
            "askthedocs-build-*"))
    except OSError:
        return
    uid = os.getuid() if hasattr(os, "getuid") else None
    for folder in folders:
        try:
            st = folder.stat()
            if uid is not None and st.st_uid != uid:
                continue
            if (now - st.st_mtime) > _STALE_AFTER_S:
                shutil.rmtree(folder, ignore_errors=True)
        except OSError:
            pass


class _sigterm_as_exit:
    """Turns SIGTERM into SystemExit while a build runs, so the removal
    of the staging files and the ``finally`` of the temporary folder
    run as they do for a Ctrl-C.  A second SIGTERM while they run is
    ignored: the cleaning must end.  Nothing is installed in a thread
    that is not the main one (signals cannot be caught there)."""

    def __enter__(self) -> "_sigterm_as_exit":
        import signal
        import threading
        self._before = None
        self._leaving = False
        if threading.current_thread() is threading.main_thread():
            self._before = signal.getsignal(signal.SIGTERM)
            signal.signal(signal.SIGTERM, self._raise)
        return self

    def _raise(self, signum: int, _frame: object) -> None:
        if self._leaving:
            return
        self._leaving = True
        raise SystemExit(
            f"error: the index build was ended by signal {signum} "
            "(SIGTERM); the previous index stands unchanged")

    def __exit__(self, *_exc: object) -> bool:
        if self._before is not None:
            import signal
            signal.signal(signal.SIGTERM, self._before)
        return False


def failure_sentence(exc: BaseException, final_dir: Path) -> str:
    """One sentence for a build the system stopped (no room, no
    right, a disk error, SQLite): the reason and the place, then what
    stands.  The CLI prints it alone (exit code 1); the service's
    rebuild reports it as the job's failure."""
    reason = (getattr(exc, "strerror", None) or str(exc)
              or exc.__class__.__name__)
    place = getattr(exc, "filename2", None) or getattr(exc, "filename", None)
    if place:
        place = Path(place)
        if place.name.startswith("."):
            # a staging file or a copy aside: its folder is the place
            place = place.parent
        where = f"at {place}"
    else:
        # SQLite says the reason alone; the database is written in the
        # temporary build folder, never beside the index
        where = (f"while building in the temporary folder for the "
                 f"index home {final_dir}")
    return (f"error: the index build stopped: {reason} {where}; "
            "the previous index stands unchanged")


def _undo_swap(aside: list[tuple[Path, Path, Path]],
               staged: list[tuple[Path, Path]],
               *, preexisting: set[Path] | None = None,
               replacing: bool = True) -> None:
    """After a failed step of the swap: put the old files back where
    the replace already ran, remove any newly placed file that did not
    exist before the swap and whose replace ran (a first build), and
    remove every staging file and unused copy aside.  Before the replace
    phase starts (*replacing* is False), no destination is removed or
    overwritten even when a staging copy failed before creating its file.
    Once all staging copies exist and *replacing* is True, a staging
    file that is gone means its replace consumed it.  A copy aside that
    could not be put back stays (the old file exists there alone), and
    the error that names it replaces the one caught."""
    aside_dests = {dest for _keep, dest, _stage in aside}
    existed_before = preexisting if preexisting is not None else set()
    kept: list[str] = []
    for keep, dest, stage in reversed(aside):
        if replacing and not stage.exists():
            try:
                os.replace(keep, dest)
            except OSError:
                kept.append(str(keep))
        else:
            try:
                keep.unlink(missing_ok=True)
            except OSError:
                pass
    for stage, dest in reversed(staged):
        if (replacing and dest not in aside_dests
                and dest not in existed_before and not stage.exists()):
            try:
                dest.unlink(missing_ok=True)
            except OSError:
                pass
        try:
            stage.unlink(missing_ok=True)
        except OSError:
            pass
    if kept:
        raise RuntimeError(
            "error: the index swap failed and could not be undone; the "
            "old files are kept whole beside the index: "
            + ", ".join(kept))


def _ensure_private_dir(path: Path) -> None:
    """Create *path* if absent, setting 0o700 on POSIX when newly created."""
    floor.ensure_private_dir(path)


def stage_and_swap(pairs: list[tuple[Path, Path]]) -> None:
    """Copy each ``(built_src, dest)`` to a unique staging file beside
    *dest*, back up any existing *dest* via hard link (or copy fallback),
    and replace all destinations as one act with rollback on any error."""
    import shutil
    tag = f"{socket.gethostname()}.{os.getpid()}"
    staged: list[tuple[Path, Path]] = []
    aside: list[tuple[Path, Path, Path]] = []
    preexisting: set[Path] = set()
    replacing = False
    try:
        for src, dest in pairs:
            _ensure_private_dir(dest.parent)
            if dest.exists():
                preexisting.add(dest)
            # named BEFORE its copy starts: a copy that fails is in
            # the list the removal reads
            stage = dest.parent / f".{dest.name}.{tag}.staging"
            staged.append((stage, dest))
            shutil.copyfile(src, stage)
        for stage, dest in staged:
            if dest.exists():
                # named BEFORE creating the backup so a failed copy or
                # a signal mid-copy is removed by _undo_swap; prefer a
                # hard link (zero extra bytes on the same filesystem)
                # with a copy fallback when links are refused
                keep = dest.parent / f".{dest.name}.{tag}.aside"
                aside.append((keep, dest, stage))
                try:
                    os.link(dest, keep)
                except OSError:
                    shutil.copyfile(dest, keep)
        replacing = True
        for stage, dest in staged:
            os.replace(stage, dest)
    except BaseException:
        _undo_swap(aside, staged, preexisting=preexisting, replacing=replacing)
        raise
    for keep, _dest, _stage in aside:
        # the swap landed: a copy aside that cannot be removed is swept
        # by the next build, never a failed setup
        try:
            keep.unlink(missing_ok=True)
        except OSError:
            pass


def _index_build(repos: dict[str, Path], *, bar: Progress,
                 build_dir: Path | None, final_dir: Path,
                 carry_from: Path | None,
                 install_icon: bool) -> tuple[dict, Path | None]:
    """The build itself, after the sweep and under the SIGTERM handler
    of :func:`run_index_build` (its docstring states the contract)."""
    import shutil
    import tempfile

    iter_repo = repos[floor.ITER_REPO]
    carry_from = carry_from if (carry_from and Path(carry_from).is_file()) \
        else None

    # the enumeration is real seconds of silent work (tens of
    # thousands of stat calls on the full corpus): the busy line
    # covers it in BOTH faces - the CLI terminal and the web progress
    # modal's first frames - so the run never reads as stalled before
    # the pending table lands.  Cleared by the first stage.
    bar.begin_busy("counting the corpus")

    # fast pre-scan enumeration, no hashing and no PDF probing: the
    # per-category counts the pending list shows (module attribution
    # mirrors the categories the stages will cross), the switch-entry
    # total from the census universe, and the global file total
    doc_counts: dict[str, int] = {}
    for leg in sorted(repos):
        for repo, rel, _p in corpus.walk_sources({leg: repos[leg]}):
            cat = corpus.doc_category(repo, rel)
            doc_counts[cat] = doc_counts.get(cat, 0) + 1
    src_totals: dict[str, int] = {}
    for p in fortran.walk_paths(iter_repo):
        cat = fortran.source_category(p.relative_to(iter_repo).as_posix())
        src_totals[cat] = src_totals.get(cat, 0) + 1
    switch_entries = len(set(switches.census_reads(iter_repo))
                         | set(switches.documented_defaults(iter_repo))
                         | set(switches.documented_aliases(iter_repo))
                         | set(switches.prohibited_switches(iter_repo)))
    bar.set_pending(_pending_entries(doc_counts, src_totals,
                                     switch_entries))
    bar.start(files_total=sum(doc_counts.values()) + sum(src_totals.values()),
              legs_total=len(repos))

    # the single visit: extract, classify, and chunk each document
    # once, one indexing stage per category; the cache carries the
    # chunks to the build so nothing is extracted twice
    stages = _DocStages(bar, doc_counts)
    preextracted: dict[str, dict] = {}
    parts: list[dict] = []
    for leg in sorted(repos):
        parts.append(corpus.scan({leg: repos[leg]}, progress=stages,
                                 file_bar=bar, preextracted=preextracted,
                                 on_file_done=bar.tick))
    stages.close()
    manifest = _merge_manifests(parts, repos)

    companions = _COMPANIONS
    temp_ctx = (tempfile.TemporaryDirectory(prefix="askthedocs-build-")
                if build_dir is None else None)
    work_dir = Path(temp_ctx.name) if temp_ctx is not None else Path(build_dir)
    try:
        if temp_ctx is None:
            shutil.rmtree(work_dir, ignore_errors=True)
            work_dir.mkdir(parents=True, exist_ok=True)
        corpus.write_manifest(manifest, work_dir / "corpus.json")
        summary = build_mod.build(
            manifest, repos, work_dir / locate.DB_NAME,
            work_dir / locate.SUMMARY_NAME,
            switches_path=work_dir / "switches.json",
            include_fortran=True, carry_from=carry_from, progress=bar,
            preextracted=preextracted)
        # every companion lands or none does: prove every file exists
        # and validates in the local build dir BEFORE touching final_dir
        for name in companions:
            if not (work_dir / name).is_file():
                raise RuntimeError(
                    f"error: the build did not produce {name}; nothing was "
                    "changed (the previous index, if any, still stands)")
        bar.begin_busy("verifying the index")
        locate.validate_store(work_dir / locate.DB_NAME)

        # copy each built artifact to a unique staging file inside
        # final_dir, then os.replace on the same filesystem.  The
        # four land as one: every old file is backed up before the
        # first replace, a refused step puts back the files replaced
        # before it, and no staging file survives any failure
        stage_and_swap([(work_dir / name, final_dir / name)
                        for name in companions])
    finally:
        if temp_ctx is not None:
            temp_ctx.cleanup()
        else:
            shutil.rmtree(work_dir, ignore_errors=True)

    # a proven index in a moved home leaves its address in the
    # default location: every later face (the service included)
    # finds it without the variable; a build back into the default
    # clears any stale address
    if final_dir.resolve() != locate.user_share().resolve():
        locate.record_home(final_dir)
    else:
        locate.clear_recorded_home()

    # the desktop icon is OPT-IN (--icon / the `shortcut` command):
    # a build touches the index and nothing else by default. When
    # asked for, enhancement-never-gate: an icon failure is a note,
    # never a failed setup.
    icon_path = None
    if install_icon:
        try:
            from askthedocs import shortcut
            icon_path = shortcut.install()
        except (SystemExit, OSError) as exc:
            print(f"note: the desktop icon was not installed: {exc}")

    bar.end_busy()
    bar.finish()
    return summary, icon_path


def run_setup(path: Path | str | None = None, *, force: bool = False,
              share: Path | None = None,
              install_icon: bool = False) -> int:
    """The `setup` verb: gate, pending list, then build (or verdict).

    *install_icon* is opt-in: a build touches the index and nothing
    else in the user's environment by default. `--icon` installs (or
    refreshes) the desktop icon, and an icon failure never fails
    setup (enhancement-never-gate); the explicit `shortcut` command
    remains the no-rebuild path to one.

    Raises :class:`askthedocs.floor.FloorError` when the floor fails;
    the caller prints it and exits nonzero.
    """
    # the destination resolves BEFORE the gate: the recorded root the
    # gate's ladder reads moved with the index when the home is
    # redirected (--home / $ASKTHEDOCS_HOME; the per-user share
    # otherwise)
    share = locate.index_home() if share is None else Path(share)
    # a home under a folder that cannot be entered is named before any
    # work: the gate, the pending list and the build would all run first
    if floor.probe_readable(share) is None:
        raise floor.UnreadablePathError(
            floor.unreadable_path_message(share, "index home"))
    report = floor.check_floor(path, share=share)
    print(f"SOLPS-ITER checkout: {report.iter_path}  "
          f"(found via {report.via})")
    if not report.ok:
        raise SystemExit(floor.format_refusal(report))
    absent = [name for name, present in report.optional if not present]
    if absent:
        print("not on this machine: "
              + ", ".join(f"{name} (optional; not indexed)"
                          for name in absent))
    print("note: some course and plot documents contain dense vector "
          "figures; a single page of those can take tens of seconds "
          "(the line under the stage names the file being worked)")

    db_path = share / locate.DB_NAME
    # the install-time fact every later gate and freshness check
    # reads back: the index knows where it was born, so the
    # service and the CLI resolve the corpus from ANY directory
    floor.record_root(report.iter_path, share=share)
    if db_path.is_file() and not force:
        return _freshness_block(db_path, report)
    _require_fts5()
    # a redirected build names the default-location index it leaves
    # untouched (the move recipe keeps that one instead of paying a
    # fresh build)
    if locate.index_home_redirected():
        share_db = locate.user_share() / locate.DB_NAME
        if share_db.is_file():
            print(f"note: the index at {share_db} stays untouched; "
                  f"this build writes the index home {share} (the "
                  "README tells how to move an index without "
                  "rebuilding)")

    repos = report.repos
    bar = Progress()
    # the shared display-driven rebuild (the service's reindex job
    # runs the same driver, so both faces show the same lines); the
    # forced rebuild carries from the index it replaces and lands in
    # a temporary directory that swaps in only on success
    try:
        summary, icon_path = run_index_build(
            repos, bar=bar, build_dir=None,
            final_dir=share, carry_from=db_path,
            install_icon=install_icon)
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from None
    print("=" * 72)
    # the completion block speaks chunks, classified by where each
    # chunk was extracted from (one vocabulary everywhere -
    # documents, switch entries, procedures - never "sources" or
    # "units"; the visitor-vs-extracted distinction lives in the
    # table above, this block counts what became searchable)
    chunks = summary["chunks"]
    per_cluster = chunks["per_cluster"]
    per_source = chunks["per_source"]
    extracted = summary["sources"]["extracted"]
    switch_total = per_cluster.get("source_switch", 0)
    proc_total = per_cluster.get("fortran_source", 0)
    fortran_files_n = ((summary.get("fortran") or {}).get("files")
                       or {}).get("indexed", 0)

    def _n(count: int, noun: str) -> str:
        # pluralize the LAST word only ("switch entry" -> "switch
        # entries", never "switch entrys"); irregulars by map
        if count == 1:
            return f"1 {noun}"
        head, _, last = noun.rpartition(" ")
        plural = {"entry": "entries"}.get(last, last + "s")
        return f"{count:,} {head + ' ' if head else ''}{plural}"

    docs_by_leg: dict[str, int] = {}
    for src in extracted:
        leg = src.split("/", 1)[0]
        docs_by_leg[leg] = docs_by_leg.get(leg, 0) + per_source.get(src, 0)
    doc_chunks = sum(docs_by_leg.values())
    parts = [f"{doc_chunks:,} from {_n(len(extracted), 'document')}"]
    if switch_total:
        parts.append(_n(switch_total, "switch entry"))
    if proc_total:
        parts.append(f"{_n(proc_total, 'procedure')} from "
                     f"{_n(fortran_files_n, 'fortran file')}")
    print(f"setup complete: {_n(chunks['total'], 'chunk')} "
          f"({', '.join(parts)})")
    print("legs:")
    for name, present in [(floor.ITER_REPO, True), *report.optional]:
        if not present:
            print(f"  {name:<16} absent: not indexed on this machine")
            continue
        doc_n = sum(1 for src in extracted
                    if src.split("/", 1)[0] == name)
        doc_c = docs_by_leg.get(name, 0)
        leg_switches = switch_total if name == floor.ITER_REPO else 0
        leg_procs = proc_total if name == floor.ITER_REPO else 0
        leg_total = doc_c + leg_switches + leg_procs
        parts = [f"{doc_c:,} from {_n(doc_n, 'document')}"]
        if leg_switches:
            parts.append(_n(leg_switches, "switch entry"))
        if leg_procs:
            parts.append(f"{_n(leg_procs, 'procedure')} from "
                         f"{_n(fortran_files_n, 'fortran file')}")
        # ONE line per leg, however long - the same convention the
        # headline, the index path and the remove command already
        # follow (no wrap-at-the-frame: the frame was never a
        # uniform bound, so only some legs obeying it was arbitrary)
        print(f"  {name:<16} indexed: {leg_total:,} chunks "
              f"({', '.join(parts)})")
    failed_srcs = summary["sources"]["failed"]
    if failed_srcs:
        # skip-and-name in ONE line, however long (the legs' own
        # convention): the first three names; the summary file holds
        # every name with its reason
        names = ", ".join(f["source"] for f in failed_srcs[:3])
        more = len(failed_srcs) - 3
        verb = "was" if len(failed_srcs) == 1 else "were"
        extra = f", and {more} more" if more > 0 else ""
        print(f"note: {_n(len(failed_srcs), 'source')} could not be "
              f"read and {verb} skipped: {names}{extra} "
              f"(each recorded in {locate.SUMMARY_NAME} beside the "
              f"index)")
    import shutil
    import sys
    console = shutil.which("askthedocs") or str(
        Path(sys.executable).with_name("askthedocs"))
    print(f"Total time: {elapsed_str(bar.elapsed)}")
    print("=" * 72)
    print(f"index can be found here: {db_path}")
    if locate.index_home_redirected():
        print("  (the index home: outside every checkout, found from "
              "any directory, survives re-clones)")
        print(f"  index home: {share} (--home / $ASKTHEDOCS_HOME)")
        print("  every face finds it: the location is recorded, no "
              "export needed")
        print(f"  export ASKTHEDOCS_HOME={share} only to override the "
              "recorded location")
    else:
        print("  (the per-user location: outside every checkout, found from "
              "any directory, survives re-clones)")
    print("=" * 72)
    print("what's next:")
    print("  1. the web version: ranked search with citations, in "
          "your browser")
    print(f"     CLI startup: {console} open")
    if icon_path is not None:
        # the icon IS the same launch one gesture away; the line names
        # the click target, omitted when no icon was installed
        print(f"     Icon startup: {icon_path}")
    print("  2. a search from the terminal")
    print(f'       {console} search "drifts"')
    print("  3. ask an AI assistant: connect it through MCP and it "
          "searches for you")
    print('     ("Ask an assistant" in the manual is the wiring recipe)')
    print("=" * 72)
    _install_notice(report, share)
    return 0


def pip_command(iter_path: Path | str | None = None) -> str:
    """The pip beside the interpreter in use (:func:`floor.pip_command`,
    the one implementation of both packages)."""
    return floor.pip_command(iter_path)


def install_remedy(iter_path: Path | str | None = None) -> str:
    """The pip-install command matching the extras present in this
    environment: CLI-only, [web], [mcp], or [web,mcp]; its pip is the
    one beside the interpreter in use (:func:`pip_command`)."""
    import importlib.util
    extras: list[str] = []
    for extra, mod in (("web", "fastapi"), ("mcp", "mcp")):
        try:
            present = importlib.util.find_spec(mod) is not None
        except (ImportError, ValueError):
            present = False
        if present:
            extras.append(extra)
    spec = (f"'tools/askthedocs[{','.join(extras)}]'" if extras
            else "tools/askthedocs")
    return (f"re-run {pip_command(iter_path)} install {spec} "
            "from the clone root (the README's Updates section)")


def _install_notice(report: floor.FloorReport, share: Path) -> None:
    """The build-act staleness check (never on read paths): one line
    when the checkout moved past the recorded install commit."""
    from askthedocs import stamp
    notice = stamp.check_and_notice(
        report.iter_path, share, remedy=install_remedy(report.iter_path))
    if notice:
        print(notice)
