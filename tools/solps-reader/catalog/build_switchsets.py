#!/usr/bin/env python3
"""SwitchJoin out/switchsets.json — the documentation<->run join artifact.

Every cataloged run's effective switch-set in ONE deterministic JSON, so
docs and runs join from either side without anyone re-parsing a deck:
per run  {switch: {value, source_file, vs_default, default}}  (the run
-> docs direction) plus an inverted index  switch -> [{run, value,
default}]  (the citation -> runs direction; keys are exactly askthedocs
source_switch section names, i.e. switches.json `switch` names — zero
fuzzy matching).

`default` (SwitchDefaults, additive: schema stays /1, keys only ever
added) is the inventory row's default string
VERBATIM, usable values and prose ("See description…") alike; a null
inventory default is stored as null; the two unknown_to_inventory names
carry NO default key.  Display-only, never re-compared: vs_default
classifications stay exactly the rules above, and the parity
between the two (same|differs <=> non-null default, no_default <=>
null, unknown <=> key absent) always holds, so
display and classification can never drift.  No defensive
transformation: a default is stored as b2input.xml gives it,
quotes or no quotes, and nothing is stripped.

All rules, cited one by one:

- Effective deck: whole-file vpath shadowing — runs/Makefile:131
  (`vpath %.dat .:$(baserundir)`) searches the run dir FIRST, the family
  baserun second; the winner is the only deck the solver sees
  (Makefile:192,194,196 `cp $^`).  Never key-merged.
- Scan region: b2mnds.F reads the label pair (b2rflb, :156), physics
  segments to the `*endphy` terminator (b2rfcp, :172; terminator
  b2rfcp.F:317), then the switch scan to EOF (:234-246).  Only
  post-`*endphy` lines are switches — the physics rows above (e.g. the
  `' -1'` cflim card) are NOT switches.
- Line syntax: comment iff line[0] in `* ! #` or all blank (is_comment.F
  :6-9); a switch is a line whose space/tab-stripped form starts with
  `'` (strip_spaces.F:11); list-directed two-token read (b2mnds.F:240):
  name = first quoted token, value = second token (quoted keeps content
  verbatim incl. blanks; unquoted runs to the first blank; the rest of
  the line is ignored — trailing `# ...` notes).  Names lowercased on
  storage (chcase, b2mod_ipmain.F:67-68); values stored verbatim
  (:96); re-setting replaces, so the LAST occurrence in file order wins
  (:83-87).
- Commented out: a switch line whose quoted NAME starts with `#`.  The
  solver stores it under the hashed name (ipsetc, verbatim like any
  other), but no consumer ever queries a `#`-name (ipgetc on an absent
  name is a no-op, b2mod_ipmain.F:140-141), so the line is inert: the
  deck author's own deactivation spelling.  Such lines are excluded
  from the switch map and every count/classification, and recorded
  VERBATIM (name and value, same read as an active switch) in the
  per-run `commented_out` group, never silently dropped.  A VALUE
  starting with `#` (`'name' '#value'`) is NOT commented out: the
  solver stores the value, and a numeric read of it stops the run at
  startup ("invalid stored value", ipgeti.F/ipgetr.F err=91
  xerrab), so the line stays a visible set switch: a never-working
  value has diagnostic value.  Only provably-inert spellings are
  hidden: the line-initial `#` comment (already skipped above) and
  this in-name `#`.
- Unreadable lines: the two-token read has no error branch, so a line
  whose quote never closes or whose name carries no value is a line
  the SOLVER itself cannot read; there is no correct reading to
  recover.  The scan skips such lines and NAMES them (per-line warning
  + the run's parse_skips record in the artifact); a deck with no
  `*endphy` at all (a pure switch-list file of an older version) is a
  per-run named absence, the deck-less precedent, never a fatal error.
- vs_default ladder: obsolete/prohibited (listed in B2.5's ipprhp
  routine, rejected at startup via xerrab) takes top precedence;
  otherwise strip both sides (inventory defaults carry their b2input.xml
  quoting — unquoted first, matching exact switch names, documented
  aliases, then '*' / '.' wildcard patterns); if BOTH sides parse as
  Fortran reals (``D``/``d`` -> ``E``; the solver's re-read is e32.0,
  ipgetr.F:22) -> numeric equality; else exact string equality.  Enum:
  same | differs | no_default_in_inventory (in the inventory
  but documented:false, default null — known read, no default recorded;
  distinct from unknown_to_inventory, census) | obsolete/prohibited
  (listed in ipprhp) | unknown_to_inventory (absent from the inventory —
  honest version drift, listed verbatim, never dropped).  When both an
  alias and its canonical switch appear in the same deck, precedence
  follows B2.5's ``if (v.eq.<default>) call ipget*(alias, v)`` guard:
  a non-default canonical wins (alias tagged ``shadowed_by``), while a
  canonical at its documented default still lets a non-default alias
  take effect (canonical tagged ``overridden_by_alias``).

The switch inventory is BUILT here, never read from a sibling: the
byte-identical twin module both packages ship
(solps_reader.switch_inventory) reads the checkout's own B2.5 sources
(the Fortran read-site census plus the b2input.xml documented
defaults).  Freshness: the switch sources are fingerprinted (a stat
fingerprint, schema-stamped) at every build.  Unchanged sources reuse
the cached inventory; moved sources rebuild it BEFORE any
classification, so a build always classifies against the code it is
built from.  The inventory's folder is <sources dir>/inventory/, given by
--sources (the placement doctrine; direct calls default beside the
default sources file, the same rule the analysis cache follows).  No
resolvable checkout, a checkout whose B2.5 submodule was never
initialized, or a switch documentation the reader can no longer read
(broken XML, no module named b2mn.dat, the switch element renamed):
the build CONTINUES with a named absence (every run catalogs without
its switch set; the reason and the remedy ride the artifact and the
pages; never a partial classify, never a traceback).  At every build
the lines of the reading check (solps_reader.b2_5_drift) precede the
inventory's status when the modules/B2.5 of the checkout is not the
one the expected manifest beside this builder records.
Deck bytes decode as latin-1 (1:1 byte map, never fails; one AUG deck
carries a U+2116 glyph on a junk post-endphy line, ignored by the
scan, and names/values are pure ASCII, proven by the b2mn.prt
parity).  Deterministic: sorted structures, sort_keys JSON, no
timestamps.  Run with the SOLPS-Reader venv interpreter (house rule).
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree as ET


def _is_file_quiet(path: Path) -> bool:
    """``is_file()`` that answers False on a denied path instead of
    raising: on some Python versions the floor's denial raises where
    3.13+ answers False.  A family whose baserun cannot be read
    carries no base-deck entry (the honest absence), and the denial
    itself is already named by the manifests stage."""
    try:
        return path.is_file()
    except OSError:
        return False

from build_manifests import find_run_dirs, md5_of
import runs_source
from solps_reader import b2_5_drift, catalog_sources, floor, switch_inventory

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"

#: the inventory folder rides the sources file's directory (the
#: placement doctrine: the CLI hands --sources down, so a builder
#: subprocess never guesses a home; a direct call defaults beside the
#: default sources file, the same rule the analysis cache follows)
INVENTORY_NAME = "inventory"

#: freshness version of the fingerprint record itself; bump when the
#: fingerprint's inputs change meaningfully (the twin's SCHEMA rides
#: the record too, so an extraction change already invalidates)
FP_SCHEMA = "catalog-switch-fingerprint/3"


def inventory_dir(sources_file: Path | None = None) -> Path:
    """<sources dir>/inventory/: where the built switches.json and its
    fingerprint live."""
    base = (Path(sources_file).expanduser() if sources_file is not None
            else catalog_sources.sources_path()).parent
    return base / INVENTORY_NAME


def fingerprint_sources(iter_repo: Path) -> str:
    """Stat fingerprint over exactly the files the twin reads: the two
    documentation files plus every .F/.F90 under modules/B2.5/src.
    A touched, added, or deleted source moves it; two untouched
    copies of one tree agree."""
    h = hashlib.sha256(
        f"{FP_SCHEMA}\n{switch_inventory.SCHEMA}\n"
        f"{switch_inventory.EXTRACTION_VERSION}\n".encode("utf-8"))
    files = [iter_repo / rel for rel in (switch_inventory.B2INPUT,
                                         switch_inventory.ENTITIES)]
    files = [p for p in files if p.is_file()]
    src_root = iter_repo / switch_inventory.B2_SRC
    files.extend(p for p in src_root.rglob("*")
                 if p.suffix in switch_inventory.FORTRAN_EXTS)
    for p in sorted(files, key=lambda q: q.relative_to(iter_repo).as_posix()):
        st = p.stat()
        h.update(f"{p.relative_to(iter_repo).as_posix()}\x00"
                 f"{st.st_size}\x00{st.st_mtime_ns}\n".encode("utf-8"))
    return h.hexdigest()


class InventoryMissing(Exception):
    """No usable switch inventory: *reason* names what is missing,
    *remedy* the command that fixes it (the named-absence story the
    build continues with; never a traceback, never a partial
    classify)."""

    def __init__(self, reason: str, remedy: str):
        super().__init__(reason)
        self.reason = reason
        self.remedy = remedy


def _said(catalog_tree: Path, iter_path: Path, counts: dict,
          status: str, *, cache_dir: Path | None = None) -> str:
    """The status line of the inventory, preceded by the lines of the
    reading check when the ``modules/B2.5`` of the checkout is not the
    one the expected manifest of *catalog_tree* records."""
    lines = b2_5_drift.notice(catalog_tree, iter_path, here=counts,
                              cache_dir=cache_dir)
    return "\n".join([*lines, status])


def _module_holds_other_names(iter_path: Path) -> bool:
    """True when the module b2mn.dat of ``b2input.xml`` holds elements
    yet yielded zero documented switches: either the ``switch`` element
    was renamed, or the ``name`` child inside ``switch`` was renamed.
    A module with no element at all documents no switch and is not a
    defect."""
    try:
        xml_path = iter_path / switch_inventory.B2INPUT
        ent_path = iter_path / switch_inventory.ENTITIES
        root = ET.fromstring(switch_inventory._expand_entities(
            xml_path.read_text(encoding="utf-8"),
            ent_path.read_text(encoding="utf-8") if ent_path.is_file() else ""))
    except (ET.ParseError, OSError, UnicodeDecodeError, ValueError):
        return False
    for module in root.findall("module"):
        if module.get("name") == "b2mn.dat":
            if not list(module):
                return False
            switches = module.findall(".//switch")
            if not switches:
                return True
            return not any((sw.findtext("name") or "").strip()
                           for sw in switches)
    return False


def ensure_inventory(inv_dir: Path) -> tuple[Path, str]:
    """Freshness-gated inventory build through the twin.

    Returns (switches.json path, status line for stdout).  Reuses the
    cached copy when the switch sources' fingerprint matches; rebuilds
    and rewrites it when they moved.  The crash-safe order writes the
    inventory first and the fingerprint after, so an interrupted write
    can only cost a rebuild, never a stale classify.  Raises
    InventoryMissing when no checkout resolves, when the checkout
    carries no b2input.xml, or when the switch documentation can no
    longer be read.  The status line carries the lines of the reading
    check first when the modules/B2.5 of the checkout is not the one
    the expected manifest beside this builder records.
    """
    try:
        _root, iter_path, via = floor.discover()
    except floor.FloorError as exc:
        raise InventoryMissing(
            f"no SOLPS-ITER checkout the search could find "
            f"({exc})",
            "use a checkout the tools can find (Quick start in the "
            "README names the clone), or point "
            f"${floor.REPOS_ENV} at it") from exc
    if not (iter_path / switch_inventory.B2INPUT).is_file():
        if (iter_path / b2_5_drift.SUBMODULE / ".git").exists():
            # the submodule stands initialized and its documentation is
            # gone: B2.5 moved it
            raise InventoryMissing(
                f"{switch_inventory.B2INPUT} is not in this checkout",
                "if B2.5 moved its switch documentation, a newer "
                "version of solps-reader may know where")
        raise InventoryMissing(
            f"the checkout at {iter_path} carries no "
            f"{switch_inventory.B2INPUT} (the B2.5 submodule looks "
            "uninitialized)",
            f"run: git -C {iter_path} submodule update --init "
            "modules/B2.5")
    try:
        inv_dir.mkdir(parents=True, exist_ok=True)
        inv_path = inv_dir / "switches.json"
        fp_path = inv_dir / "switches-fingerprint.json"
        fp = fingerprint_sources(iter_path)
    except OSError as exc:
        raise InventoryMissing(
            f"cannot read B2.5 switch sources or create inventory folder "
            f"({exc})",
            "check permissions on modules/B2.5 and the catalog home") from exc
    try:
        rec = json.loads(fp_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        rec = None
    if (rec is not None and inv_path.is_file()
            and rec.get("fp_schema") == FP_SCHEMA
            and rec.get("twin_schema") == switch_inventory.SCHEMA
            and rec.get("fingerprint") == fp):
        try:
            cached = json.loads(inv_path.read_text(encoding="utf-8"))
            here = cached["counts"]
            if (isinstance(cached, dict) and isinstance(here, dict)
                    and isinstance(cached.get("switches"), list)
                    and all(k in here
                            for k in ("switches", "documented", "read_sites"))):
                return inv_path, _said(
                    HERE, iter_path, here,
                    "switch inventory: reused, sources unchanged",
                    cache_dir=inv_dir)
        except (OSError, ValueError, KeyError, TypeError):
            pass
    try:
        inv = switch_inventory.inventory(iter_path)
    except ET.ParseError as exc:
        raise InventoryMissing(
            f"{switch_inventory.B2INPUT} is not well-formed XML "
            f"(line {exc.position[0]}, column {exc.position[1]})",
            "the file is broken in this checkout") from exc
    except UnicodeDecodeError as exc:
        bad = switch_inventory.B2INPUT
        try:
            (iter_path / switch_inventory.B2INPUT).read_text(encoding="utf-8")
        except UnicodeDecodeError:
            bad = switch_inventory.B2INPUT
        except OSError:
            pass
        else:
            bad = switch_inventory.ENTITIES
        raise InventoryMissing(
            f"{bad} is not text in UTF-8 ({exc.reason})",
            "the file is broken in this checkout") from exc
    except (StopIteration, ValueError):
        raise InventoryMissing(
            f"{switch_inventory.B2INPUT} holds no module named b2mn.dat",
            "if B2.5 moved its switch documentation, a newer version "
            "of solps-reader may know where") from None
    except OSError as exc:
        raise InventoryMissing(
            f"cannot read B2.5 switch sources in {iter_path} ({exc})",
            "check permissions on modules/B2.5 and retry") from exc
    if inv["counts"]["documented"] == 0 and _module_holds_other_names(iter_path):
        raise InventoryMissing(
            f"{switch_inventory.B2INPUT} holds no switch in its module "
            "named b2mn.dat (its elements are named differently)",
            "if B2.5 changed its switch documentation, a newer version "
            "of solps-reader may know where")
    try:
        switch_inventory.write_inventory(inv, inv_path)
        fp_path.write_text(json.dumps({
            "fp_schema": FP_SCHEMA,
            "twin_schema": switch_inventory.SCHEMA,
            "fingerprint": fp}, indent=1, allow_nan=False) + "\n",
            encoding="utf-8")
    except OSError as exc:
        raise InventoryMissing(
            f"cannot write cached switch inventory under {inv_dir} ({exc})",
            "check permissions or free space in the catalog home") from exc
    return inv_path, _said(HERE, iter_path, inv["counts"],
                           f"switch inventory: built from {iter_path} "
                           f"({inv['counts']['switches']} switches)",
                           cache_dir=inv_dir)

SCHEMA = "catalog-switchsets/1"
VS_DEFAULT_VALUES = (
    "same", "differs", "no_default_in_inventory",
    "obsolete/prohibited", "unknown_to_inventory",
)
DECK_DIR = "baserun"

RULES = {
    "effective_deck": (
        "whole-file shadowing, never key-merged: vpath %.dat .:baserundir "
        "searches the run dir first, then the family baserun "
        "(SOLPS-ITER/runs/Makefile:131; recipe cp $^ :192,194,196)"
   ),
    "defaults": (
        "absent keys are never ipsetc-ed, the consumer default survives "
        "(b2mnds.F:234-246; ipgetc no-action b2mod_ipmain.F:140-141): "
        "absent == not set, never unknown"
   ),
    "syntax": (
        "post-*endphy scan only (b2mnds.F:156/:172, b2rfcp.F:317); comment "
        "iff line[0] in *!# or blank (is_comment.F:6-9); switch lines are "
        "quote-led after space/tab strip (strip_spaces.F:11); list-directed "
        "2-token read (b2mnds.F:240); names lowercased (chcase "
        "b2mod_ipmain.F:67-68); values verbatim (:96); last occurrence "
        "wins (:83-87)"
   ),
    "vs_default": (
        "obsolete/prohibited (listed in subroutine ipprhp of "
        "modules/B2.5/src/utility/b2mod_ipmain.F, rejected at startup via "
        "xerrab) takes precedence over all other rungs; otherwise strip "
        "both sides (inventory defaults unquoted from their b2input.xml "
        "form, matching exact switch names first, documented aliases "
        "second, and '*' / '.' wildcard patterns third; when both an "
        "alias and its canonical switch are set in the same deck, B2.5 "
        "reads the alias behind if (v.eq.<default>): a non-default "
        "canonical wins and tags the alias shadowed_by, whereas a "
        "canonical left at its documented default still lets a "
        "non-default alias take effect and tags the canonical "
        "overridden_by_alias); both sides Fortran reals (D/d->E, e32.0 "
        "ipgetr.F:22) -> numeric equality; else exact string equality"
   ),
    "commented_out": (
        "a switch line whose quoted NAME starts with '#' is commented "
        "out: the solver stores it under the hashed name (ipsetc, "
        "verbatim) but no consumer ever queries a '#'-name (ipgetc "
        "no-op, b2mod_ipmain.F:140-141), so it is inert; excluded "
        "from the switch map, the unknown ledger, and every count, "
        "kept verbatim in the per-run commented_out group. A VALUE "
        "starting with '#' is NOT commented out: the solver stores it, "
        "and a numeric read stops the run at startup with 'invalid "
        "stored value' (ipgeti.F/ipgetr.F err=91), so such a line "
        "stays a visible set switch"
   ),
    "family_decks": (
        "the baserun/b2mn.dat of each family, parsed once with the "
        "same scan: the BASE the run pages' vs-base delta reads "
        "(site-side, never re-parsed from disk); a family without a "
        "baserun dir carries no entry: every member then runs its "
        "own deck whole"
   ),
}

# the default column's own provenance sentence, formatted with
# the join census measured at build time (usable = non-null, non-prose;
# prose = the measured 'See description*' forms; missing = an indexed
# name absent from the inventory — 0 by construction, never assumed).
DEFAULT_RULE = (
    "per-entry `default` = the pinned inventory row's default VERBATIM "
    "(usable values and 'See description' prose alike; null stays null; "
    "unknown_to_inventory names carry NO default key; display only, "
    "never re-compared, vs_default stays the vs_default rules; join over "
    "the indexed switches: {usable} usable / {prose_or_null} prose-or-null"
    " / {missing} missing"
)


def is_comment(line: str) -> bool:
    """is_comment.F:6-9 — first character of the RAW line, or all blank."""
    return not line.strip() or line[0] in "*!#"


def parse_deck(
        text: str) -> tuple[dict[str, str], list[dict], dict[str, str]]:
    """Effective switch map {lowercased name: stripped value} per the
    b2mnds.F post-*endphy scan (rules cited in the module docstring),
    plus one record per switch line the scan could not read:
    {"line": <1-based number>, "reason": <plain words>}, plus the
    commented-out map {lowercased '#'-name: stripped value}: switch
    lines whose quoted NAME starts with '#' (inert by construction;
    see the module docstring's commented-out rule).  Commented-out
    lines are read with the SAME two-token read as active switches
    (value verbatim; unreadable ones land in the skip records like any
    defect), so the per-run record is a faithful echo of what the
    solver stored, never a re-interpretation.

    A line whose value quote never closes, whose name quote never
    closes, or whose switch name carries no value, is a line the
    SOLVER itself cannot read (the two-token read in b2mnds.F has no
    error branch: a solver run stops on such a line), so there is no
    correct reading to recover.  The line is skipped and named, never
    guessed.  Raises ValueError on a deck with no `*endphy` terminator
    line: that is not a deck form this scan knows (the pure
    switch-list files of some older versions carry none), and the
    caller catalogs the run without a switch set, the deck-less
    precedent, rather than guess.
    """
    lines = text.splitlines()
    try:
        start = next(i for i, ln in enumerate(lines)
                     if ln.strip() == "*endphy") + 1
    except StopIteration:
        raise ValueError("no *endphy terminator line") from None
    switches: dict[str, str] = {}
    skipped: list[dict] = []
    commented: dict[str, str] = {}
    for n, ln in enumerate(lines[start:], start + 1):
        if is_comment(ln):
            continue
        s = ln.strip(" \t")
        if not s.startswith("'"):
            continue  # not a switch line; the scan ignores it
        m = re.match(r"'([^']*)'", s)
        if m is None:
            skipped.append({"line": n, "reason":
                            "the switch name opens with a quote that "
                            "never closes"})
            continue
        name = m.group(1)
        rest = s[m.end():].lstrip(" \t")
        if not rest:
            skipped.append({"line": n, "reason":
                            "no value after the switch name"})
            continue
        if rest.startswith("'"):
            vm = re.match(r"'([^']*)'", rest)
            if vm is None:
                skipped.append({"line": n, "reason":
                                "the value opens with a quote that "
                                "never closes"})
                continue
            value = vm.group(1)
        else:
            value = rest.split()[0]
        # the commented-out rule: the quoted NAME starts with '#'
        # (a VALUE starting with '#' stays a normal set switch; the
        # stance and its startup-stop reason live in the rules text)
        if name.startswith("#"):
            commented[name.lower()] = value.strip()
        else:
            switches[name.lower()] = value.strip()
    return switches, skipped, commented


_REAL = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([eEdD][+-]?\d+)?$")


def as_real(token: str) -> float | None:
    """Fortran real or None. `D`/`d` exponents normalised to `E`
    (the solver's own re-read is e32.0, ipgetr.F:22)."""
    if _REAL.match(token):
        return float(token.replace("D", "E").replace("d", "e"))
    return None


def default_of(inv_row: dict) -> str | None:
    """Inventory default, unquoted and stripped. switches.json stores the
    b2input.xml text verbatim, so numeric defaults read as \"'1.0'\"."""
    d = inv_row["default"]
    if d is None:
        return None
    if len(d) >= 2 and d[0] == "'" and d[-1] == "'":
        d = d[1:-1]
    return d.strip()


def classify(value: str, inv_row: dict | None) -> str:
    """The vs_default ladder: obsolete/prohibited for switches listed in
    B2.5's ipprhp (takes precedence even if still in b2input.xml or
    ipget); unknown_to_inventory for switches absent from the inventory;
    no_default_in_inventory for documented:false rows (known read, no
    default recorded); then the numeric / string rungs."""
    if inv_row is None:
        return "unknown_to_inventory"
    if inv_row.get("prohibited"):
        return "obsolete/prohibited"
    d = default_of(inv_row)
    if d is None:
        return "no_default_in_inventory"
    a, b = as_real(value), as_real(d)
    if a is not None and b is not None:
        return "same" if a == b else "differs"
    return "same" if value == d else "differs"


class MissingDeckError(RuntimeError):
    """A run (and its family baserun) carries no b2mn.dat at all.

    The deck is an input, not an output: a run can exist without one.
    The build treats it as a named per-run absence (the same treatment
    a missing b2time history gets), never a fatal error: one deck-less run must not cost
    the other several hundred their switch sets.
    """


def effective_b2mn(run_dir: Path) -> tuple[Path, str]:
    """Resolve the ONE b2mn.dat make would hand the solver (vpath rule,
    runs/Makefile:131): run dir shadows the deck WHOLE-FILE."""
    run_file = run_dir / "b2mn.dat"
    if run_file.is_file():
        return run_file, "run"
    deck_file = run_dir.parent / DECK_DIR / "b2mn.dat"
    if deck_file.is_file():
        return deck_file, "deck"
    raise MissingDeckError(
        f"no effective b2mn.dat for {run_dir} (neither the run dir nor "
        f"the family {DECK_DIR} carries one)"
   )


def build(groups: list[dict] | None = None,
          inventory_path: Path | None = None) -> dict:
    """Assemble the catalog-switchsets/1 artifact dict over the
    display-ordered catalog groups (sick groups skipped — the
    resolver already named them).  *inventory_path* is the cached
    switches.json ensure_inventory() resolved; a caller with no
    inventory uses build_absent() instead."""
    if groups is None:
        groups = runs_source.resolve_groups()
    if inventory_path is None:
        raise SystemExit(
            "inventory missing: no path given (the inventory state is "
            "inconsistent?); delete the inventory folder and "
            "rebuild")
    if not inventory_path.is_file():
        raise SystemExit(
            f"inventory missing: {inventory_path} vanished between "
            "resolution and read; rebuild")
    inv = json.loads(inventory_path.read_bytes().decode("latin-1"))
    by_name = {s["switch"]: s for s in inv["switches"]}
    wildcards = switch_inventory.compile_inventory_wildcards(inv["switches"])

    walk = [(g["path"], g["slug"], run_dir)
            for g in groups if g["status"] == "ok"
            for run_dir in find_run_dirs(g["path"])]
    runs_block: dict[str, dict] = {}
    effective: dict[str, dict] = {}
    absent: dict[str, str] = {}
    for root, group_slug, run_dir in walk:
        rel = run_dir.relative_to(root)
        if not rel.parts:
            print(
                f"error: {root} is itself a single run; add its parent folder instead",
                file=sys.stderr,
            )
            raise SystemExit(2)
        name = f"{group_slug}/{rel.as_posix()}"
        try:
            deck_file, source = effective_b2mn(run_dir)
        except MissingDeckError as exc:
            # fires on BOTH the computed and the reused path: the run
            # catalogs without a switch set, its page states the reason
            print(f"warning: {name}: {exc}; "
                  "switch set skipped, run cataloged without it")
            absent[name] = str(exc)
            continue
        disp = f"{group_slug}/{deck_file.relative_to(root).as_posix()}"
        try:
            switches, skipped, commented = parse_deck(
                deck_file.read_bytes().decode("latin-1"))
        except ValueError as exc:
            # a deck that IS present but is not the deck form this scan
            # knows (a pure switch-list file of an older version, no
            # *endphy): the deck-less precedent, named per run, never
            # one bad deck costing every other run its switch set
            print(f"warning: {name}: {disp}: {exc}; not a deck form "
                  "this scan knows; switch set skipped, run cataloged "
                  "without it")
            absent[name] = (f"the effective b2mn.dat {disp}: {exc} "
                            "(not a deck form this scan knows)")
            continue
        for sk in skipped:
            print(f"warning: {name}: {disp}: line {sk['line']}: "
                  f"{sk['reason']}; line skipped")
        sw_entries: dict[str, dict] = {}
        unknown_names: list[str] = []
        doc_false_names: list[str] = []
        prohibited_map: dict[str, str] = {}
        alias_shadowed: dict[str, str] = {}
        alias_overriding_default: dict[str, str] = {}
        resolved_rows = {
            key: switch_inventory.lookup_switch(key, by_name, wildcards)
            for key in switches
        }
        vs_by_key = {
            key: classify(value, resolved_rows[key])
            for key, value in switches.items()
        }
        for key in sorted(switches):
            value = switches[key]
            row = resolved_rows[key]
            vs = vs_by_key[key]
            item: dict = {
                "value": value,
                "source_file": source,
                "vs_default": vs,
            }
            if row is not None:
                # additive: the inventory default VERBATIM (null
                # stays null); unknown names carry no default key.
                item["default"] = row["default"]
                if row.get("alias_of"):
                    canonical = row["alias_of"]
                    item["alias_of"] = canonical
                    if canonical in switches and vs != "obsolete/prohibited":
                        canon_vs = vs_by_key[canonical]
                        if canon_vs == "differs":
                            item["shadowed_by"] = canonical
                            alias_shadowed[key] = canonical
                        elif canon_vs == "same" and vs == "differs":
                            alias_overriding_default.setdefault(canonical, key)
                if row["switch"] != key:
                    item["matched_pattern"] = row["switch"]
                elif row.get("matched_pattern"):
                    item["matched_pattern"] = row["matched_pattern"]
                if row.get("prohibited"):
                    msg = (row.get("prohibited_message")
                           or "Obsolete/prohibited switch")
                    item["prohibited_message"] = msg
                    prohibited_map[key] = msg
                elif not row["documented"]:
                    doc_false_names.append(key)
            else:
                unknown_names.append(key)
            sw_entries[key] = item
        for canonical, alias in alias_overriding_default.items():
            sw_entries[canonical]["overridden_by_alias"] = alias
        runs_block[name] = {
            "switch_count": len(switches),
            # additive, only when the scan skipped lines: the durable
            # record behind the warnings (stdout scrolls, the
            # artifact stays)
            **({"parse_skips": skipped} if skipped else {}),
            "switches": sw_entries,
            "unknown_to_inventory": sorted(unknown_names),
            "documented_false": {
                "count": len(doc_false_names),
                "switches": sorted(doc_false_names),
            },
            # additive, only when the deck sets switches prohibited by
            # B2.5's ipprhp routine
            **({"obsolete_prohibited": {
                    "count": len(prohibited_map),
                    "switches": dict(sorted(prohibited_map.items()))}}
               if prohibited_map else {}),
            # additive, only when a deck sets both an alias and a
            # non-default canonical switch (canonical wins; alias ignored)
            **({"alias_shadowed": {
                    "count": len(alias_shadowed),
                    "switches": dict(sorted(alias_shadowed.items()))}}
               if alias_shadowed else {}),
            # additive, only when a deck sets a canonical at its
            # documented default together with a non-default alias
            # (B2.5 tests if (v.eq.<default>) and reads the alias)
            **({"alias_overriding_default": {
                    "count": len(alias_overriding_default),
                    "switches": dict(sorted(alias_overriding_default.items()))}}
               if alias_overriding_default else {}),
            # additive, only when the deck comments switches out: the
            # verbatim record behind every exclusion (the parity rule
            # solver echo = active + commented out reads THIS group)
            **({"commented_out": {"count": len(commented),
                                  "switches": commented}}
               if commented else {}),
        }
        effective[name] = {
            # group-qualified runs-relative identity (stable under any
            # rung the root resolved through — never a machine path)
            "path": f"{group_slug}/"
                    f"{deck_file.relative_to(root).as_posix()}",
            "bytes": deck_file.stat().st_size,
            "md5": md5_of(deck_file), "source_file": source,
        }

    # family base decks: the
    # baserun deck parsed ONCE per family — the reference the run
    # pages' vs-base delta reads.  Whole-file shadowing makes this
    # the honest base: a run with its own b2mn.dat REPLACES the deck
    # (the delta is value-vs-value against THIS block, computed by
    # the site from the artifact, never re-parsed from disk).  Keyed
    # by the run_family identity the index uses (group/family);
    # families without a baserun dir carry no entry — the honest
    # absence the family page states.
    family_decks: dict[str, dict] = {}
    families_failed: set[str] = set()
    for root, group_slug, run_dir in walk:
        rel = run_dir.relative_to(root)
        if not rel.parts:
            continue
        fam_key = f"{group_slug}/{rel.parts[0]}"
        if fam_key in family_decks or fam_key in families_failed:
            continue
        deck_file = root / rel.parts[0] / DECK_DIR / "b2mn.dat"
        if not _is_file_quiet(deck_file):
            continue
        try:
            fam_switches, fam_skipped, fam_commented = parse_deck(
                deck_file.read_bytes().decode("latin-1"))
        except ValueError as exc:
            # named once per family (families_failed): the honest
            # absence the family page already states for a family
            # without a baserun dir
            families_failed.add(fam_key)
            print(f"warning: base deck {fam_key}: {exc}; not a deck "
                  "form this scan knows; family carries no base deck "
                  "entry")
            continue
        for sk in fam_skipped:
            print(f"warning: base deck {fam_key}: line {sk['line']}: "
                  f"{sk['reason']}; line skipped")
        family_decks[fam_key] = {
            "switches": fam_switches,
            "bytes": deck_file.stat().st_size,
            "md5": md5_of(deck_file),
            **({"parse_skips": fam_skipped} if fam_skipped else {}),
            # the same commented-out rule as the run decks (additive,
            # only when the base deck comments switches out)
            **({"commented_out": {"count": len(fam_commented),
                                  "switches": fam_commented}}
               if fam_commented else {}),
        }

    # Inverted index (citation -> runs): keys are exactly askthedocs
    # source_switch section names — switches present in the inventory.
    # unknown_to_inventory names stay per-run only (no askthedocs citation
    # can ever name them; the honest-absence ledger keeps them verbatim).
    inverted: dict[str, list[dict]] = {}
    for name in sorted(runs_block):
        for key, entry in runs_block[name]["switches"].items():
            if entry["vs_default"] == "unknown_to_inventory":
                continue
            pair: dict = {"run": name, "value": entry["value"],
                          "default": entry["default"]}
            if entry.get("alias_of"):
                pair["alias_of"] = entry["alias_of"]
            if entry.get("shadowed_by"):
                pair["shadowed_by"] = entry["shadowed_by"]
            if entry.get("overridden_by_alias"):
                pair["overridden_by_alias"] = entry["overridden_by_alias"]
            inverted.setdefault(key, []).append(pair)

    # join census over the indexed switches (the same ^See
    # description prose form styles by — measured, not assumed).
    usable = 0
    missing = 0
    for k in inverted:
        row = switch_inventory.lookup_switch(k, by_name, wildcards)
        if row is None:
            missing += 1
        elif (row["default"] is not None
              and not row["default"].startswith("See description")):
            usable += 1
    prose_or_null = len(inverted) - usable
    rules = {**RULES,
             "default_display": DEFAULT_RULE.format(
                 usable=usable, prose_or_null=prose_or_null, missing=missing)}

    counts = Counter(e["vs_default"]
                     for rb in runs_block.values()
                     for e in rb["switches"].values())
    # documented-but-unset — concrete live inventory switches no
    # cataloged run sets directly or through a documented alias.
    # Prohibited switches belong to their own category; wildcard pattern
    # rows (e.g. b2tqna_alfa*) cannot be set literally; aliases are
    # alternate spellings of their canonical switch rather than distinct
    # options.  Two exact identities always hold for every catalog:
    #   documented_switches
    #     == indexed_live + documented_set_via_alias + documented_not_set
    #   distinct_switches_set
    #     == indexed_live + indexed_outside_documented
    live_rows = [
        s for s in inv["switches"]
        if not s.get("prohibited")
        and not s.get("alias_of")
        and not switch_inventory.is_wildcard_pattern(s["switch"])
    ]
    live_switches = [s["switch"] for s in live_rows]
    live_set = set(live_switches)
    set_via_alias = [
        s["switch"] for s in live_rows
        if s["switch"] not in inverted
        and any(a in inverted for a in (s.get("aliases") or ()))
    ]
    via_alias_set = set(set_via_alias)
    not_set = [
        n for n in live_switches
        if n not in inverted and n not in via_alias_set
    ]
    indexed_outside_documented = sum(
        1 for k in inverted if k not in live_set
    )
    skipped_total = (
        sum(len(rb.get("parse_skips", ())) for rb in runs_block.values())
        + sum(len(fd.get("parse_skips", ()))
              for fd in family_decks.values()))
    commented_total = sum(
        len(rb.get("commented_out", {}).get("switches", {}))
        for rb in runs_block.values())
    return {
        "schema": SCHEMA,
        "vs_default_values": list(VS_DEFAULT_VALUES),
        "provenance": {
            "inventory": {
                # content identity only, never a machine path: the
                # artifact stays byte-identical whether the cached
                # inventory was freshly built or reused (the golden
                # gate depends on that); the built-or-reused verdict
                # is a stdout line, not artifact state
                "origin": ("built from the checkout's B2.5 sources "
                           "(modules/B2.5/src) at catalog build"),
                "schema": inv["schema"],
                "bytes": inventory_path.stat().st_size,
                "md5": md5_of(inventory_path),
                "counts": inv["counts"],
                "sources": inv["sources"],
            },
            "rules": rules,
            "effective_b2mn": effective,
        },
        "runs": runs_block,
        "absent": absent,
        "family_decks": family_decks,
        "inverted_index": inverted,
        "documented_not_set": not_set,
        **({"documented_set_via_alias": set_via_alias}
           if set_via_alias else {}),
        "counts": {**{v: counts.get(v, 0) for v in VS_DEFAULT_VALUES},
                   "runs": len(runs_block),
                   "absent_runs": len(absent),
                   "distinct_switches_set": len(inverted),
                   "documented_switches": len(live_switches),
                   "documented_not_set": len(not_set),
                   **({"documented_set_via_alias": len(set_via_alias)}
                      if set_via_alias else {}),
                   **({"indexed_outside_documented": indexed_outside_documented}
                      if indexed_outside_documented else {}),
                   # additive, only when lines were skipped: keeps a
                   # corpus of clean decks byte-identical
                   **({"skipped_switch_lines": skipped_total}
                      if skipped_total else {}),
                   # additive, only when switches were commented out
                   # (run decks; the same key never appears on a clean
                   # corpus)
                   **({"commented_out_switches": commented_total}
                      if commented_total else {})},
    }


def build_absent(groups: list[dict] | None,
                 absence: InventoryMissing) -> dict:
    """The named-absence artifact: no switch inventory could be built,
    and the build continues (the designed degradation).  Every cataloged
    run lands in the absent ledger with the reason and remedy, so each
    run page states it; the artifact keeps build()'s exact top-level
    shape (a test pins the key set), so every consumer renders it
    unchanged."""
    if groups is None:
        groups = runs_source.resolve_groups()
    walk = [(g["path"], g["slug"], run_dir)
            for g in groups if g["status"] == "ok"
            for run_dir in find_run_dirs(g["path"])]
    absent = {
        f"{group_slug}/{run_dir.relative_to(root).as_posix()}":
            f"no switch inventory: {absence.reason} ({absence.remedy})"
        for root, group_slug, run_dir in walk}
    return {
        "schema": SCHEMA,
        "vs_default_values": list(VS_DEFAULT_VALUES),
        "provenance": {
            "inventory": {"origin": "absent",
                          "reason": absence.reason,
                          "remedy": absence.remedy},
            "rules": dict(RULES),
            "effective_b2mn": {},
        },
        "runs": {},
        "absent": absent,
        "family_decks": {},
        "inverted_index": {},
        "documented_not_set": [],
        "counts": {**{v: 0 for v in VS_DEFAULT_VALUES},
                   "runs": 0,
                   "absent_runs": len(absent),
                   "distinct_switches_set": 0,
                   "documented_switches": 0,
                   "documented_not_set": 0},
    }


def main(argv: list[str] | None = None) -> int:
    global OUT
    import argparse
    ap = argparse.ArgumentParser(
        description="Rebuild the catalog switch-sets join from a runs tree.")
    ap.add_argument("--runs", metavar="PATH", action="append",
                    default=None,
                    help="a runs root, repeatable: the one-shot group "
                         "set for THIS build, in display order (default: "
                         "the remembered sources file + the example runs, "
                         "which always follow last)")
    ap.add_argument("--no-examples", action="store_true",
                    help="omit the example-runs group")
    ap.add_argument("--examples-only", action="store_true",
                    help="catalog ONLY the example runs: the "
                         "maintainer's certified set, whatever this "
                         "machine's remembered sources hold (the gate "
                         "builds with this)")
    ap.add_argument("--out", metavar="PATH", default=None,
                    help="the out tree to write (default: this catalog "
                         "tree's out/; the CLI writes a user's builds to "
                         "the per-user share instead)")
    ap.add_argument("--sources", metavar="PATH", default=None,
                    help="the sources file (default: the per-user "
                         "share; the CLI hands its resolved path down "
                         "so subprocesses never guess a home)")
    args = ap.parse_args(argv)
    if args.out:
        OUT = Path(args.out).expanduser()
    try:
        groups = runs_source.resolve_groups(
            ([] if args.examples_only else args.runs),
            include_examples=(not args.no_examples),
            sources_file=(Path(args.sources).expanduser()
                          if args.sources else None))
    except runs_source.RunsError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    inv_dir = inventory_dir(Path(args.sources).expanduser()
                          if args.sources else None)
    try:
        inv_path, status = ensure_inventory(inv_dir)
    except InventoryMissing as exc:
        print(f"note: {exc.reason}; switch classification skipped; "
              f"{exc.remedy}")
        art = build_absent(groups, exc)
    else:
        print(status)
        art = build(groups, inv_path)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "switchsets.json").write_text(
        json.dumps(art, indent=2, sort_keys=True, allow_nan=False) + "\n"
   , encoding="utf-8")
    c = art["counts"]
    skipped = (f", {c['absent_runs']} without a switch set (skipped)"
               if c.get("absent_runs") else "")
    lines = (f", {c['skipped_switch_lines']} unreadable deck lines "
             "skipped" if c.get("skipped_switch_lines") else "")
    commented = (f", {c['commented_out_switches']} commented out"
                 if c.get("commented_out_switches") else "")
    print(f"switchsets -> {OUT / 'switchsets.json'}: {c['runs']} runs"
          f"{skipped}, "
          f"{sum(rb['switch_count'] for rb in art['runs'].values())} "
          f"switch entries ({c['same']} same / {c['differs']} differs / "
          f"{c['no_default_in_inventory']} no-default / "
          f"{c.get('obsolete/prohibited', 0)} obsolete/prohibited / "
          f"{c['unknown_to_inventory']} unknown_to_inventory)"
          f"{commented}{lines}, "
          f"{c['distinct_switches_set']} distinct indexed switches")


if __name__ == "__main__":
    sys.exit(main())
