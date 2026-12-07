#!/usr/bin/env python3
"""State-diff decks (catalog): family pairs + the recorded compare pairs.

Family decks — for every run family whose canonical pair resolves (rule,
pinned in build_manifests.family_diff_pairs — the same function the
manifest generator uses, so generator and inventory can never disagree
on the pair), generate the A/B comparison deck with SOLPS-Reader's own
CLI:

    cli.main(["state", "diff", <A b2fstate>, <B b2fstate>, "-o", outdir])

— the -pinned import path (no parser surgery, no reimplementation
of the deck; that would re-derive, against doctrine).  The deck lands in
figures/<family>__diff/: one overlay+difference PNG per catalog field
(te, ti, ne, na_k..., po — 4 + ns figures) plus diff_summary.txt.

Recorded decks (``--recorded``) — the comparisons the user recorded via
``catalog compare A B`` sit in the sources file; each side resolves
through the catalog groups.  A side no group provides, a missing
b2fstate, or a grid/species mismatch is a NAMED skip (never a failed
build); the deck lands under <out tree>/figures/compare/<pair>__diff/.

Placement: every generated deck, family decks of ANY group, examples
included, and every recorded pair, is a build artifact and lands
under ``--out PATH``/figures/ (the CLI passes the build's own out
tree, the gate this tree's out/), never the checkout.  Nothing is
committed: the tree ships no deck bytes.

No --b2time-a/b flags: the 2588 pair's A side is ramping_drifts, whose
b2time.nc is the 2.44 GB over-guard file — with the flags omitted the
CLI renders the honest "n/a (--b2time-a not given)" lines and the pure-
python reader never touches it.  Uniform across families, so no guard
branch lives here.  No --geometry either — the measurements and
determinism proofs are on the index-grid form.

Determinism: two builds in one environment give the same bytes for
every deck file, diff_summary.txt included.  The PNGs keep the
matplotlib tEXt chunk (decks are staged, hash-pinned artifacts, and
the check rebuilds in the same environment).

Build order: run this BEFORE build_manifests.py — the comparisons block
in index.json inventories the deck; build_catalog.py stages
site/comparisons/<family>/ and site/compare/<pair>/ from that JSON.

Run with the SOLPS-Reader venv interpreter (house rule):
    ../.venv/bin/python build_diff_decks.py [family ...]
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import shutil
import socket
import sys
from pathlib import Path

import solps_reader
from solps_reader.cli import main as solps_reader_cli

import runs_source
from solps_reader import catalog_sources
from build_manifests import BuildRefusal, family_diff_pairs, run_in_progress

HERE = Path(__file__).resolve().parent


def recorded_pairs(sources_file: Path | None, groups: list[dict],
                   *, examples_only: bool = False) -> list[dict]:
    """The recorded-comparison list a build decks and inventories: the
    user's own pairs (the sources file) plus the REFERENCE SET's
    committed pairs (``data/recorded-comparisons.json``: the public
    example runs carry one so the compare verb demonstrates itself on
    every site, the certified build included).  ``--examples-only``
    (the gate's certified set) keeps the reference pairs alone; a
    build whose examples group does not stand (absent, no-runs, or
    ``--no-examples``) drops them — no reference set, no reference
    pairs, and never a named skip for content the user never chose.
    A malformed committed file fails the build loudly (it is our own
    content, the vendored-font rule)."""
    pairs = [] if examples_only else list(
        catalog_sources.load(sources_file)["comparisons"])
    stands = any(g["slug"] == runs_source.EXAMPLES_SLUG
                 and g["status"] == "ok" for g in groups)
    if stands:
        path = HERE / "data" / "recorded-comparisons.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        pairs += [dict(c, reference=True)
                  for c in data.get("comparisons") or []]
    # a user pair identical to a reference pair (the same legs, either
    # order) decks and pages ONCE — first occurrence wins, and the
    # user's pairs sit first, so the kept entry is the user's own
    # record.  Without this the deck stage generates the deck twice and
    # the site stage dies on the second pass's directory (the manual
    # pass's finding: recording the reference pair yourself).
    seen: set[frozenset[str]] = set()
    merged = []
    for c in pairs:
        key = frozenset((c.get("a", ""), c.get("b", "")))
        if key in seen:
            continue
        seen.add(key)
        merged.append(c)
    return merged


def pair_slug(a: str, b: str) -> str:
    """The recorded pair's deck/page identity: both group-qualified
    names, order-stable, self-describing."""
    return "__".join(a.split("/") + ["vs"] + b.split("/"))


def _precheck(a: Path, b: Path) -> str | None:
    """The state-diff precondition, NAMED: same guard-box grid AND
    same species signature: exactly family_diff_pairs' rule."""
    from solps_reader.state import B2fstateHeaderOnlyError, read_b2fstate_header
    headers = []
    for side in (a, b):
        try:
            headers.append(read_b2fstate_header(side, require_data=True))
        except B2fstateHeaderOnlyError as exc:
            ongoing = run_in_progress(side.parent)
            if ongoing is not None:
                return (
                    f"run in progress (.status: {ongoing}); "
                    "b2fstate has header only"
                )
            return f"unreadable b2fstate: {type(exc).__name__}: {exc}"
        except Exception as exc:
            return f"unreadable b2fstate: {type(exc).__name__}: {exc}"
    sa, sb = headers
    if tuple(sa.grid_shape) != tuple(sb.grid_shape):
        return (f"grid {tuple(sa.grid_shape)} != {tuple(sb.grid_shape)} "
                "(a diff deck needs the same grid)")
    sig = lambda st: tuple(  # noqa: E731  (local, one use, reads better)
        (sp.zamin, sp.zamax, sp.zn, sp.am) for sp in st.species)
    if sig(sa) != sig(sb):
        return ("species signatures differ "
                "(a diff deck needs the same species)")
    return None


def _resolve_side(groups: list[dict], name: str) -> tuple[Path | None,
                                                          str | None]:
    """One comparison side -> (b2fstate path, refusal reason)."""
    slug, _, rest = name.partition("/")
    for g in groups:
        if g["slug"] != slug:
            continue
        if g["status"] != "ok":
            return None, f"group {slug!r} was skipped ({g['status']})"
        st = g["path"].joinpath(*rest.split("/")) / "b2fstate"
        if not st.is_file():
            return None, f"no b2fstate at {name}"
        return st, None
    return None, f"no group provides a run named {name}"


def _rel_or_abs(path: Path, base: Path) -> str:
    """Relative path when on the same drive/mount, else resolved path."""
    try:
        return os.path.relpath(path, base)
    except ValueError:
        return str(path.resolve())


def _mpl_version() -> str:
    try:
        return importlib.metadata.version("matplotlib")
    except Exception:
        import matplotlib
        return getattr(matplotlib, "__version__", "unknown")


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# Internal format revision for cached diff decks: bump whenever the
# deck layout, figures, or summary text changes without bumping the
# package version (the same role ANALYSIS_VERSION plays in
# build_manifests.py).
DECK_FORMAT_VERSION = 1


def _deck_cache_key(a: Path, b: Path, name_a: str, name_b: str) -> str:
    payload = {
        "a": _file_sha256(a),
        "b": _file_sha256(b),
        "name_a": name_a,
        "name_b": name_b,
        "reader": solps_reader.__version__,
        "format": DECK_FORMAT_VERSION,
        "mpl": _mpl_version(),
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True).encode("utf-8")
    ).hexdigest()


def _deck_stamp_path(out: Path, cache_dir: Path | None) -> Path:
    base = (cache_dir if cache_dir is not None
            else catalog_sources.sources_path().parent / "cache")
    ident = hashlib.sha256(str(out.resolve()).encode("utf-8")).hexdigest()
    return base / "diff-decks" / f"{ident}.json"


def _deck_is_fresh(out: Path, stamp_path: Path, key: str) -> bool:
    if not (out / "diff_summary.txt").is_file() or not stamp_path.is_file():
        return False
    try:
        data = json.loads(stamp_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if data.get("key") != key:
        return False
    recorded = data.get("files")
    if not isinstance(recorded, dict) or not recorded:
        return False
    current = {}
    try:
        for p in sorted(out.iterdir()):
            if p.is_file():
                st = p.stat()
                current[p.name] = [st.st_size, st.st_mtime_ns]
    except OSError:
        return False
    return current == recorded


def _deck_write_stamp(out: Path, stamp_path: Path, key: str) -> None:
    try:
        files = {
            p.name: [p.stat().st_size, p.stat().st_mtime_ns]
            for p in sorted(out.iterdir()) if p.is_file()
        }
        stamp_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = stamp_path.parent / (
            f".{stamp_path.name}.{socket.gethostname()}.{os.getpid()}.tmp"
        )
        tmp.write_text(
            json.dumps({"key": key, "files": files}, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        os.replace(tmp, stamp_path)
    except OSError:
        pass


def _probe_input_state_error(a: Path, b: Path) -> str | None:
    """Return a reason string if either input b2fstate fails a full read.

    Called only after ``state diff`` exits non-zero, so the happy path
    incurs no extra reads while corrupt/truncated inputs are cleanly
    distinguished from output-directory write failures (read-only/full home).
    """
    from solps_reader.state import B2fstateFormatError, read_b2fstate
    for path in (a, b):
        try:
            read_b2fstate(path)
        except (B2fstateFormatError, OSError) as exc:
            return f"{path.name}: {exc}"
    return None


def _deck(
    a: Path,
    b: Path,
    out: Path,
    name_a: str,
    name_b: str,
    cache_dir: Path | None = None,
) -> int:
    key = _deck_cache_key(a, b, name_a, name_b)
    stamp = _deck_stamp_path(out, cache_dir)
    if _deck_is_fresh(out, stamp, key):
        return 0
    if out.exists():
        shutil.rmtree(out)      # clean deck: no stale fields linger
    # the summary's first line names both runs by their catalog names:
    # those read the same wherever this tree stands, so the deck's
    # bytes do not depend on a path
    try:
        rc = solps_reader_cli(["state", "diff",
                               _rel_or_abs(a, HERE),
                               _rel_or_abs(b, HERE),
                               "--names", name_a, name_b, "-o", str(out)])
    except SystemExit as exc:
        rc = exc.code if isinstance(exc.code, int) else 1
    if rc == 0:
        _deck_write_stamp(out, stamp, key)
    else:
        if out.exists():
            shutil.rmtree(out, ignore_errors=True)
    return rc


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(
        description="Generate state-diff decks: family pairs and/or "
                    "the recorded compare pairs.")
    ap.add_argument("families", nargs="*", metavar="family",
                    help="restrict the family pass to these families "
                         "(default: every family)")
    ap.add_argument("--recorded", action="store_true",
                    help="generate decks for the comparisons recorded "
                         "in the sources file (named skips for sides "
                         "no group provides)")
    ap.add_argument("--user-families", action="store_true",
                    help="also generate the canonical family-pair "
                         "decks for every group of the catalog (examples "
                         "included; under the catalog's out tree, never the "
                         "checkout)")
    ap.add_argument("--examples-only", action="store_true",
                    help="the certified set alone: the examples group "
                         "and the reference pairs, whatever this "
                         "machine's remembered sources hold (the "
                         "gate's rebuild)")
    ap.add_argument("--out", metavar="PATH", default=None,
                    help="the out tree: generated decks land under "
                         "its figures/ folder (default: this tree's "
                         "out)")
    ap.add_argument("--sources", metavar="PATH", default=None,
                    help="the sources file (default: the per-user "
                         "share; the CLI hands its resolved path down "
                         "so subprocesses never guess a home)")
    ap.add_argument("--runs", metavar="PATH", action="append",
                    default=None,
                    help="a runs root, repeatable: the one-shot group "
                         "set for THIS run, in display order (mirrors "
                         "the other builders)")
    ap.add_argument("--no-examples", action="store_true",
                    help="omit the example-runs group")
    args = ap.parse_args(argv)
    sources_file = (Path(args.sources).expanduser()
                    if args.sources else None)
    os.chdir(HERE)  # relative diff paths resolve from here, any caller cwd
    try:
        groups = runs_source.resolve_groups(
            args.runs, include_examples=not args.no_examples,
            sources_file=sources_file)
    except runs_source.RunsError as exc:
        msg = str(exc)
        print(msg if msg.startswith("error:") else f"error: {msg}",
              file=sys.stderr)
        return 2
    if args.examples_only:
        groups = [g for g in groups
                  if g["slug"] == runs_source.EXAMPLES_SLUG]
    # every deck is a build artifact of whatever out tree this is; nothing
    # decks into the checkout
    out_figures = (Path(args.out).expanduser() / "figures"
                   if args.out else HERE / "out" / "figures")
    cache_dir = (sources_file.parent if sources_file
                 else catalog_sources.sources_path().parent) / "cache"
    n = 0
    # the family pass: every known group decks into the out tree;
    # --recorded alone skips it
    family_pass = not args.recorded or args.user_families
    if family_pass:
        wanted = set(args.families) or None
        for g in groups:
            if g["status"] != "ok":
                continue    # the resolver already named the sick groups
            figures = out_figures
            root, group_slug = g["path"], g["slug"]
            try:
                pairs = family_diff_pairs(root)
            except BuildRefusal as exc:
                print(f"error: {exc}", file=sys.stderr)
                return 2
            for family, pair, n_members, failures in pairs:
                if wanted is not None and family not in wanted:
                    continue
                for member, reason in failures:
                    print(
                        f"warning: {group_slug}/{member}: skipping b2fstate "
                        f"({reason})",
                        file=sys.stderr,
                    )
                if pair is None:
                    print(f"skip {group_slug}/{family}: {n_members} "
                          "member(s), no pair passes the state-diff "
                          "precondition")
                    continue
                a = root / pair[0] / "b2fstate"
                b = root / pair[1] / "b2fstate"
                out = figures / f"{group_slug}__{family}__diff"
                print(f"{group_slug}/{family}: {pair[0]}  ->  {pair[1]}")
                rc = _deck(a, b, out,
                           f"{group_slug}/{pair[0]}",
                           f"{group_slug}/{pair[1]}",
                           cache_dir=cache_dir)
                if rc != 0:
                    bad = _probe_input_state_error(a, b)
                    if bad is not None:
                        print(
                            f"warning: {group_slug}/{family}: skipping diff "
                            f"deck ({bad})",
                            file=sys.stderr,
                        )
                        continue
                    return rc
                n += 1
    if args.recorded:
        for c in recorded_pairs(sources_file, groups,
                                examples_only=args.examples_only):
            a_name, b_name = c["a"], c["b"]
            label = f"{a_name} vs {b_name}"
            a_st, why_a = _resolve_side(groups, a_name)
            b_st, why_b = _resolve_side(groups, b_name)
            why = why_a or why_b
            if why is None:
                why = _precheck(a_st, b_st)
            if why is not None:
                # a reference pair a partial reference set cannot
                # support drops quietly — it is our content, never a
                # user choice the honesty doctrine protects
                if not c.get("reference"):
                    print(f"skip {label}: {why}")
                continue
            out = out_figures / "compare" / f"{pair_slug(a_name, b_name)}__diff"
            print(f"{label}: generating")
            rc = _deck(a_st, b_st, out, a_name, b_name, cache_dir=cache_dir)
            if rc != 0:
                bad = _probe_input_state_error(a_st, b_st)
                if bad is not None:
                    print(
                        f"warning: {label}: skipping diff deck ({bad})",
                        file=sys.stderr,
                    )
                    continue
                return rc
            n += 1
    print(f"{n} diff decks -> {out_figures}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
