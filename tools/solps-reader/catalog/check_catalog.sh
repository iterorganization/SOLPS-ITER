#!/bin/bash
# check_catalog.sh: expected-manifest + structural test for the catalog.
#
# Nothing under catalog/out is committed. The committed anchor is the
# expected manifest of the matplotlib this check runs with:
# catalog/expected-manifest.json, and catalog/expected-manifest-matplotlib-
# <version>.json for every other matplotlib version (each list names its
# version in its record).  The file list (path, size, sha256) plus the
# key counts of a certified examples-only build, and the record of what
# the list was cut from (the B2.5 commit of the checkout, the example
# release, the matplotlib), written by solps_reader.expected_manifest.
# A PICTURE stands in the list by its PIXELS (the size and the sha256
# of its decoded RGBA data): the pixels are the same on every platform
# that runs the same matplotlib, the bytes of a PNG file are not.
#
# Stage 1 (expected-manifest): wipe out/, build the examples from
#   nothing (diff decks -> manifests -> switchsets -> site; every
#   figure and deck painted into the out tree), generate the manifest,
#   compare against the committed expected-manifest. PASS = every
#   built file matches the anchor (a picture by its pixels).
# Stage 1b (double-build identity): wipe and build again from
#   nothing; the two manifests must be identical (render
#   determinism on this machine, the scope of the claim).
# Stage 2 (structural): the pinned-facts QC over the fresh build
#   (unchanged from the committed-site era: pages, markers, counts).
#
# The B2.5 of the list: the list records the B2.5 commit it was made
#   from.  When the modules/B2.5 of this checkout stands at another
#   commit, the whole check builds at the commit of the list: a second
#   checkout in a temporary folder (every entry of this one a link, its
#   B2.5 a shared copy at that commit: solps_reader.pinned_checkout), a
#   temporary output folder, one line that says so, and nothing written
#   in this checkout or in out/.  When that commit cannot be had, the
#   check stops before any build and names the remedy.
#
# On FAIL out/ holds the NEW outputs for deliberate inspection; a
# green run leaves the final build in place (gitignored, never
# committed).  In a run at another B2.5 the temporary output holds them
# and the last line says where; a green run removes it.
#
# Usage: catalog/check_catalog.sh
# Re-cut: when a change moves what the catalog builds on purpose
#   (a change in the tools, an adopted example release, a new matplotlib,
#   or following a newer B2.5), the list is cut again by
#   solps-reader catalog recut (under the matplotlib it is for)
#   and committed (the reader's README, "When B2.5 moves").  When the
#   first stage fails it prints the two records side by side: what the
#   committed list was cut from, and what the build read.
set -u
# Resolve symlinks on $0 and clear CDPATH so an exported CDPATH never
# prints an extra line into HERE.
SCRIPT="$0"
while [ -L "$SCRIPT" ]; do
  DIR="$(CDPATH='' cd -P "$(dirname "$SCRIPT")" && pwd)"
  SCRIPT="$(readlink "$SCRIPT")"
  case "$SCRIPT" in
    /*) ;;
    *) SCRIPT="$DIR/$SCRIPT" ;;
  esac
done
HERE="$(CDPATH='' cd -P "$(dirname "$SCRIPT")" && pwd)"
# interpreter override: any Python with the reader library importable;
# default resolves the venv of any tree shape (the folded repo
# tools/.venv two levels up, the SOLPS-ITER clone root .venv three
# levels up, or the standalone package one level up) and falls back to
# python3 on PATH when no in-tree venv stands.
PY_VIA=""
if [ -n "${CATALOG_PYTHON:-}" ]; then
  PY="$CATALOG_PYTHON"
elif [ -x "$HERE/../../.venv/bin/python" ]; then
  PY="$HERE/../../.venv/bin/python"
elif [ -x "$HERE/../../../.venv/bin/python" ]; then
  PY="$HERE/../../../.venv/bin/python"
elif [ -x "$HERE/../.venv/bin/python" ]; then
  PY="$HERE/../.venv/bin/python"
elif command -v python3 >/dev/null 2>&1; then
  PY="$(command -v python3)"
  PY_VIA="python3 on PATH"
else
  PY="$HERE/../.venv/bin/python"
fi
if [ -n "$PY_VIA" ]; then
  echo "interpreter: $PY ($PY_VIA)"
fi
OUT="$HERE/out"
# the committed list of the matplotlib this Python runs with: the
# pictures a build paints depend on the matplotlib version, so one
# committed list stands per version.  A version no committed list
# names stops the check here, with the remedy (the package's own words)
CHOICE="$("$PY" -c 'import sys
from pathlib import Path
import matplotlib
from solps_reader import expected_manifest
try:
    print(expected_manifest.choose(Path(sys.argv[1]), matplotlib.__version__))
except expected_manifest.NoList as exc:
    print(exc, file=sys.stderr)
    sys.exit(2)' "$HERE" 2>&1)"
if [ $? -ne 0 ]; then
  echo "FAIL: $CHOICE"
  exit 1
fi
EXPECTED="$CHOICE"
EXPNAME="$(basename "$EXPECTED")"
echo "list: $EXPNAME (matplotlib $("$PY" -c 'import matplotlib; print(matplotlib.__version__)'))"
# the template carries X's: the form BSD and GNU mktemp both take (GNU
# refuses a name without them)
MANIFEST="$(mktemp -t check_catalog_manifest.XXXXXX)"
MANIFEST2="$(mktemp -t check_catalog_manifest2.XXXXXX)"
DIFF="$(mktemp -t check_catalog_diff.XXXXXX)"
ISO_HOME="$(mktemp -d -t check_catalog_home.XXXXXX)"
# a failed mktemp names no file: stop here, before any build (else the
# empty names read as a failing build)
if [ -z "$MANIFEST" ] || [ -z "$MANIFEST2" ] || [ -z "$DIFF" ] || [ -z "$ISO_HOME" ]; then
  echo "FAIL: mktemp made no file"; rm -f "$MANIFEST" "$MANIFEST2" "$DIFF" 2>/dev/null; rm -rf "$ISO_HOME" 2>/dev/null; exit 1
fi
# success cleans up; a failure keeps the three temporary files only
# after the stage-1 diff is written (the one path that names them),
# and the scratch when built out of tree; the traps clean what they
# catch (Ctrl-C, SIGTERM), and a hard kill (SIGKILL, a scheduler's
# kill) cannot be caught and cleans nothing.
SCRATCH=""
KEEP=0
OUTOPT=()
cleanup() {
  rc=$?
  [ -n "$ISO_HOME" ] && rm -rf "$ISO_HOME"
  if [ $rc -eq 0 ] || [ "$KEEP" -eq 0 ]; then
    rm -f "$MANIFEST" "$MANIFEST2" "$DIFF"
  fi
  if [ $rc -eq 0 ]; then
    [ -n "$SCRATCH" ] && rm -rf "$SCRATCH"
  fi
}
on_signal() {
  rm -f "$MANIFEST" "$MANIFEST2" "$DIFF"
  [ -n "$SCRATCH" ] && rm -rf "$SCRATCH"
  [ -n "$ISO_HOME" ] && rm -rf "$ISO_HOME"
  exit 130
}
trap cleanup EXIT
trap on_signal INT TERM

# Isolate SOLPS_READER_HOME so the check never mutates the user's real
# ~/.local/share/solps_reader/inventory/ or catalog/cache/.  Link any
# already-discovered example runs into the isolated home first so
# runs_source.resolve_examples() still finds them.
EX_DIR="$("$PY" - "$HERE" <<'PYEOF' 2>/dev/null || true
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import runs_source
try:
    ex, _via = runs_source.resolve_examples(cwd=Path(sys.argv[1]))
    print(ex)
except runs_source.RunsError:
    pass
PYEOF
)"
if [ -n "$EX_DIR" ] && [ -d "$EX_DIR" ]; then
  mkdir -p "$ISO_HOME/runs"
  ln -s "$EX_DIR" "$ISO_HOME/runs/examples"
fi
SOLPS_READER_HOME="$ISO_HOME"
export SOLPS_READER_HOME

# The B2.5 of the list beside the B2.5 of this checkout.  "same" builds
# as always.  "none" (a list cut before the commit was recorded, or no
# checkout the builders can find) goes on as before.  "differs" builds
# at the commit of the list, in temporary folders: the builders take
# the second checkout through $SOLPS_REPOS_ROOT and write into a
# temporary out/.
PIN="$("$PY" - "$EXPECTED" "$HERE" <<'PYEOF'
import sys
from pathlib import Path
from solps_reader import expected_manifest, floor
try:
    record = expected_manifest.load(Path(sys.argv[1])).get("cut_from") or {}
except (OSError, ValueError):
    record = {}
ref = record.get("b2_5_commit")
if not ref:
    print("none")
    sys.exit(0)
try:
    _root, iter_path, _via = floor.discover(cwd=Path(sys.argv[2]))
except floor.FloorError:
    print("none")
    sys.exit(0)
clone = expected_manifest.b2_5_commit(iter_path)
if clone is None or clone == ref:
    print("none" if clone is None else "same")
    sys.exit(0)
print(f"differs {ref} {clone} {iter_path}")
PYEOF
)" || { echo "FAIL: the B2.5 of the list and of this checkout could not be read"; exit 1; }
case "$PIN" in
  differs\ *)
    REF="$(printf '%s\n' "$PIN" | cut -d' ' -f2)"
    CLONE="$(printf '%s\n' "$PIN" | cut -d' ' -f3)"
    ITERP="$(printf '%s\n' "$PIN" | cut -d' ' -f4-)"
    SCRATCH="$(mktemp -d -t check_catalog_b25.XXXXXX)"
    if [ -z "$SCRATCH" ] || [ ! -d "$SCRATCH" ]; then
      echo "FAIL: mktemp made no folder"; exit 1
    fi
    if ! PINROOT="$("$PY" -c 'import sys
from pathlib import Path
from solps_reader.pinned_checkout import pinned_root
print(pinned_root(sys.argv[1], sys.argv[2], sys.argv[3], fetch=True))' \
        "$ITERP" "$REF" "$SCRATCH" 2>"$SCRATCH/pin.err")"; then
      # the remote answered and does not hold the commit: no connection
      # will bring it; the list has to be cut again
      LASTERR="$(tail -n 1 "$SCRATCH/pin.err" 2>/dev/null)"
      case "$LASTERR" in
        *"gone from the remote"*)
          echo "FAIL: $EXPNAME was made from B2.5 ${REF:0:8}, and that commit is gone from the remote of the submodule (its history was rewritten). Cut the list again at your modules/B2.5 and commit the list it names: solps-reader catalog recut"
          ;;
        *)
          echo "FAIL: $EXPNAME was made from B2.5 ${REF:0:8}. This machine does not have that commit and could not download it. Connect and run the check again, or make $EXPNAME again at your modules/B2.5: solps-reader catalog recut"
          ;;
      esac
      tail -n 1 "$SCRATCH/pin.err" 2>/dev/null | sed 's/^/  /'
      rm -rf "$SCRATCH"; SCRATCH=""
      exit 1
    fi
    echo "$EXPNAME was made from B2.5 ${REF:0:8}. This clone stands at ${CLONE:0:8}: the check builds at ${REF:0:8}, in temporary folders"
    SOLPS_REPOS_ROOT="$PINROOT"
    export SOLPS_REPOS_ROOT
    OUT="$SCRATCH/out"
    OUTOPT=(--out "$OUT")
    ;;
esac

# Read-only checkout fallback: when $HERE is not writable and B2.5
# matched, build into a temporary output folder instead of $HERE/out.
if [ -z "$SCRATCH" ] && [ ! -w "$HERE" ]; then
  SCRATCH="$(mktemp -d -t check_catalog_ro.XXXXXX)"
  if [ -z "$SCRATCH" ] || [ ! -d "$SCRATCH" ]; then
    echo "FAIL: mktemp made no folder"; exit 1
  fi
  OUT="$SCRATCH/out"
  OUTOPT=(--out "$OUT")
fi

# --examples-only: the certified set, whatever this machine's
# remembered sources hold (the maintainer's personal groups and
# comparisons never enter the gate proof). Every build starts from
# NOTHING: figures and decks are painted into the out tree, never staged
# from the tree.
fail() {
  # a failure KEEPS its folders for inspection: a run at another B2.5
  # says where its output stands
  echo "FAIL: $1"
  if [ -n "$SCRATCH" ]; then echo "the temporary output of this run stands at: $OUT"; fi
  exit 1
}

build_examples() {
  rm -rf "$OUT"
  # ${OUTOPT[@]+"${OUTOPT[@]}"} avoids an "unbound variable" error on an
  # empty array under set -u on macOS bash 3.2, while preserving spaces.
  if ! (cd "$HERE" && "$PY" "$HERE/build_diff_decks.py" --examples-only --recorded --user-families ${OUTOPT[@]+"${OUTOPT[@]}"}) >/dev/null; then
    fail "build_diff_decks.py exited nonzero (out/ wiped)"
  fi
  if ! (cd "$HERE" && "$PY" "$HERE/build_manifests.py" --examples-only ${OUTOPT[@]+"${OUTOPT[@]}"}) >/dev/null; then
    fail "build_manifests.py exited nonzero"
  fi
  if ! (cd "$HERE" && "$PY" "$HERE/build_switchsets.py" --examples-only ${OUTOPT[@]+"${OUTOPT[@]}"}) >/dev/null; then
    fail "build_switchsets.py exited nonzero"
  fi
  if ! (cd "$HERE" && "$PY" "$HERE/build_catalog.py" ${OUTOPT[@]+"${OUTOPT[@]}"}) >/dev/null; then
    fail "build_catalog.py exited nonzero"
  fi
}

manifest_of() {
  # the list, written by the package's own list maker (the recut command
  # writes the same list with the same record): every built file with its
  # size and sha256, the key counts, and the record of what the build read
  "$PY" - "$OUT" "$HERE" <<'PYEOF'
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[2])          # the builders' own runs ladder
import runs_source
from solps_reader import expected_manifest
out, here = Path(sys.argv[1]), Path(sys.argv[2])
examples, _via = runs_source.resolve_examples(cwd=here)
print(expected_manifest.text(out, examples, cwd=here))
PYEOF
}

[ -f "$EXPECTED" ] || {
  echo "FAIL: $EXPECTED missing (the committed anchor; the re-cut note stands in this script's header)"
  exit 1
}

build_examples
manifest_of > "$MANIFEST"
if ! diff -u "$EXPECTED" "$MANIFEST" >"$DIFF" 2>&1; then
  echo "FAIL: build differs from the committed expected-manifest (out/ holds the new build)"
  "$PY" - "$EXPECTED" "$MANIFEST" <<'PYEOF'
import sys
from pathlib import Path
from solps_reader import expected_manifest
print(expected_manifest.two_records(Path(sys.argv[1]), Path(sys.argv[2])))
PYEOF
  echo "when a change moved what the catalog builds on purpose (the tools, an adopted example release, a new matplotlib, or following a newer B2.5), cut the list again: solps-reader catalog recut (the reader's README, 'When B2.5 moves'); when your checkout is simply behind, update its submodules first"
  KEEP=1
  echo "diff kept at: $DIFF"
  if [ -n "$SCRATCH" ]; then
    echo "the temporary output of this run stands at: $OUT"
  fi
  head -40 "$DIFF"
  exit 1
fi
echo "PASS stage 1: examples build matches the committed expected-manifest"

build_examples
manifest_of > "$MANIFEST2"
if ! cmp -s "$MANIFEST" "$MANIFEST2"; then
  echo "FAIL: double-build identity broken (two from-nothing builds differ)"
  diff -u "$MANIFEST" "$MANIFEST2" | head -40
  exit 1
fi
echo "PASS stage 1b: double-build identity (manifest stable across rebuilds)"

if ! "$PY" - "$OUT" "$EXPECTED" <<'EOF'
import json, re, sys
from pathlib import Path
from urllib.parse import quote

out = Path(sys.argv[1])
# the two counts of the switch sets come from the list, never from a
# number written here: a list made again at another B2.5 carries them
from solps_reader import expected_manifest
try:
    listed = expected_manifest.switch_counts(Path(sys.argv[2]))
except ValueError as exc:
    print(f"FAIL: {exc}")
    sys.exit(1)
runs = json.loads((out / "index.json").read_text())["runs"]
idx = (out / "site" / "index.html").read_text()
# the name IS the path: group/family/run as real directories
def _page(name):
    return out.joinpath("site", *name.split("/")) / "index.html"
# index alignment, shape-proof under the per-family tables: every
# manifest run renders a landing row and owns a page
for r in runs:
    assert r["name"] in idx, f"index missing run row: {r['name']}"
    assert _page(r["name"]).is_file(), f"missing page: {r['name']}"
run = _page("example-runs/ITER_2275_Donly_20MW/run_restart").read_text()
for needle in ("plateaued", "68af8ded", "181, 182",
               "units per the solver manual"):
    assert needle in run, f"2275 page missing: {needle}"
# the deck marker lives on the FAMILY PAGE (the
# base deck renders once per family — baserun-data-once); the run
# page carries the vs-base delta instead
fam_pg = _page("example-runs/ITER_2275_Donly_20MW").read_text()
assert "example-runs__ITER_2275_Donly_20MW__baserun.json" in fam_pg, \
    "2275 family page missing deck marker"
assert "<h2>Family base deck</h2>" in fam_pg, "family page missing base anchor"
assert _page("example-runs/ITER_2275_Donly_20MW/run_restart") \
    .parent.joinpath("wall_loads.png").is_file()
# the multi-species ITER_2171 run carries the same wall-load figure
assert _page("example-runs/ITER_2171_D+He+Be+Ne/run") \
    .parent.joinpath("wall_loads.png").is_file()
# one deck manifest per run family; run input_deck links resolve
families = {r["run_family"] for r in runs}
deck_files = sorted((out / "manifests" / "decks").glob("*__baserun.json"))
assert len(deck_files) == len(families), \
    f"deck manifests {len(deck_files)} != run families {len(families)}"
for r in runs:
    m = json.loads((out / r["manifest"]).read_text())
    if m.get("input_deck"):
        assert (out / m["input_deck"]).is_file(), \
            f"unresolved input_deck: {r['name']} -> {m['input_deck']}"
# every classifiable run's page renders its sparkline strip —
# one inline SVG per active monitor, count == the manifest's monitors
# (JSON-driven geometry, no staged assets); the guard-skipped run carries
# the honest absence note instead, never a blank.  No run page
# references convergence.png and none is staged.
n_spark = 0
for r in runs:
    m = json.loads((out / r["manifest"]).read_text())
    page = _page(r["name"]).read_text()
    sp = ((m.get("convergence") or {}).get("sparklines")) or {}
    if (m.get("convergence") or {}).get("verdict"):
        mons = sp.get("monitors") or {}
        assert mons, f"classifiable run without sparklines: {r['name']}"
        n_svg = page.count('<svg class="spark"')
        assert n_svg == len(mons), \
            f"{r['name']}: sparklines {n_svg} != manifest monitors {len(mons)}"
        assert "convergence.png" not in page, f"{r['name']}: retired PNG referenced"
        assert not _page(r["name"]).parent.joinpath("convergence.png").exists(), \
            f"{r['name']}: retired convergence.png still staged"
        n_spark += 1
    else:
        assert "convergence sparklines not generated" in page, \
            f"skip note missing: {r['name']}"
        assert '<svg class="spark"' not in page, \
            f"stray sparkline on skipped run: {r['name']}"
# the ramping_drifts page FLIPPED note -> sparkline strip when
# the guard repeal let its one 2.44 GB b2time.nc through — 9/9 strips,
# the physical span over its 100,001 records, and the classifier's
# actual verdict (evolving; an early preview said near-plateau — pinned
# is what _classify_trace computes, never the preview).
ramp = _page("example-runs/ITER_2588_drifts/ramping_drifts").read_text()
assert "2.5e-07 s -&gt; 2.5e-01 s over 100001 records" in ramp, \
    "ramping_drifts physical-span line missing"
assert ramp.count('<svg class="spark"') == 3, "ramping_drifts sparklines != 3"
assert ">evolving</span>" in ramp, "ramping_drifts verdict badge missing"
assert "Not assessed" not in ramp, "ramping_drifts still carries the old skip note"
assert n_spark == 9, f"sparkline strips {n_spark} != 9 (9/9 coverage)"
# the wall gate: every run page states its wall figure or exactly why there
# is none, decided from the manifest's wall_geometry JSON alone.
# A recorded figure entry whose verdict is a pass must be embedded
# + staged; every other verdict
# renders the honest note — and NO page references a wall PNG the
# manifest does not record.
n_wallfig = n_wallnote = 0
for r in runs:
    m = json.loads((out / r["manifest"]).read_text())
    page = _page(r["name"]).read_text()
    if (m.get("wall_geometry") or {}).get("figure"):
        n_wallfig += 1
        assert '<img src="wall_loads.png"' in page, f"{r['name']}: figure not embedded"
        assert _page(r["name"]).parent.joinpath("wall_loads.png").is_file(), \
            f"{r['name']}: recorded figure not staged"
    else:
        n_wallnote += 1
        assert "wall figure not generated" in page, f"{r['name']}: wall note missing"
        assert '<img src="wall_loads.png"' not in page, \
            f"{r['name']}: unrecorded wall PNG referenced"
        assert not _page(r["name"]).parent.joinpath("wall_loads.png").exists(), \
            f"{r['name']}: unrecorded wall PNG staged"
assert n_wallfig == 2, f"wall figures {n_wallfig} != 2 (the wall gate pass set)"
assert n_wallnote == 7, f"wall notes {n_wallnote} != 7"
# every recorded diff deck has a comparison page staging the
# whole deck, and each member run page links to its family's page.
comps = json.loads((out / "index.json").read_text()).get("comparisons", [])
n_diff = 0
for c in comps:
    if not c.get("deck"):
        continue
    n_diff += 1
    fam = c["run_family"]
    cdir = out / "site" / "comparisons" / fam
    assert (cdir / "index.html").is_file(), f"missing comparison page: {fam}"
    assert (cdir / "diff_summary.txt").is_file(), f"summary not staged: {fam}"
    for name, entry in sorted(c["files"].items()):
        staged = cdir / name
        assert staged.is_file(), f"{fam}/{name}: deck file not staged"
        if name.endswith(".png"):
            # a staged picture is the recorded one when its PIXELS are
            # (its file bytes depend on the platform)
            from solps_reader import picture
            assert picture.facts(staged) == {"bytes": entry["bytes"], "md5": entry["md5"]}, \
                f"{fam}/{name}: staged picture has other pixels than the index records"
        else:
            assert staged.stat().st_size == entry["bytes"], f"{fam}/{name}: size drift"
    for member in c["pair"]:
        # members are group-relative; the page identity is the group-
        # qualified name (run pages sit at depth 3)
        group = fam.split("/")[0]
        page = _page(f"{group}/{member}").read_text()
        # hrefs are percent-encoded with explicit index.html ('+' slugs
        # and bare directory URLs both break file:// navigation)
        assert f'href="../../../comparisons/{quote(fam)}/index.html"' in page, \
            f"{member}: comparison link missing"
assert n_diff == 3, f"diff decks {n_diff} != 3 (pair count)"
# the switchsets join artifact exists, declares its schema, and
# covers exactly the manifest run set (goldens untouched — the
# file is additive to out/, manifests themselves unchanged).
ss_path = out / "switchsets.json"
assert ss_path.is_file(), "out/switchsets.json missing "
ss = json.loads(ss_path.read_text())
assert ss.get("schema") == "catalog-switchsets/1", "switchsets schema key wrong"
assert set(ss["runs"]) == {r["name"] for r in runs}, \
    "switchsets run coverage != manifest run set"
# every run page carries its Switches section — the FULL
# artifact table (row count == switch_count, the Files-table
# no-truncation rule) + one pinned value per run (the b2mndr_ntim
# final, set by all 9 runs).
for r in runs:
    name = r["name"]
    page = _page(name).read_text()
    assert "<h2>Switches" in page, f"switches section missing: {name}"
    # the section heading links the switch index (back-link half
    # of the site linkage; run pages sit at depth 3)
    assert 'href="../../../switches/index.html"' in page, \
        f"switch index link missing: {name}"
    entry = ss["runs"][name]
    tbl = page.split('<table class="switches">', 1)[1].split("</table>", 1)[0]
    assert tbl.count("<tr>") == entry["switch_count"] + 1, \
        f"{name}: switch rows {tbl.count('<tr>')} != switch_count {entry['switch_count']} + header"
    ntim = entry["switches"]["b2mndr_ntim"]["value"]
    assert f'<td class="mono">{ntim}</td>' in tbl, \
        f"{name}: b2mndr_ntim final {ntim!r} not rendered verbatim"
    # the documented-default column — header wording + one pinned
    # default per run page (b2mndr_ntim, set by all 9 runs, default '1')
    assert '<th scope="col">documented default</th>' in tbl, \
        f"{name}: documented-default column header missing"
    d_ntim = entry["switches"]["b2mndr_ntim"]["default"]
    assert f'<td class="ddef ddef-val">{d_ntim}</td>' in tbl, \
        f"{name}: b2mndr_ntim documented default {d_ntim!r} not rendered"
# the commented-out rule on the certified set: the AUG_28903 decks that
# comment '#b2stbr_eir_src_nhist' out lose their unknown mislabel: the
# unknown count drops to the real-drift names, the exclusion is
# recorded in the artifact, and the run page names it ONLY in the
# two-column table under the grey line (never a switch table row,
# never an unknown-list entry).  The two counts are the list's.
assert ss["counts"]["unknown_to_inventory"] == listed["switches_unknown"], \
    f"unknown count {ss['counts']['unknown_to_inventory']} != " \
    f"{listed['switches_unknown']} (the count of the list)"
assert ss["counts"].get("commented_out_switches", 0) == listed["switches_commented_out"], \
    f"commented-out count {ss['counts'].get('commented_out_switches', 0)} != " \
    f"{listed['switches_commented_out']} (the count of the list)"
aug = [r["name"] for r in runs
       if r["name"].startswith("example-runs/AUG_28903_D+N_drifts/")]
assert len(aug) == 2, f"AUG_28903 runs {len(aug)} != 2"
for name in aug:
    page = _page(name).read_text()
    co = (ss["runs"][name].get("commented_out") or {}).get("count", 0)
    assert co == 1, f"{name}: commented_out group != 1 entry"
    assert ("Commented out in this deck: 1 (kept in the deck file, "
            "not used by the run)") in page, f"{name}: grey line missing"
    main_tbl = page.split('<table class="switches">', 1)[1]
    main_tbl = main_tbl.split("</table>", 1)[0]
    assert "#b2stbr_eir_src_nhist" not in main_tbl, \
        f"{name}: commented-out name back in the switch table"
    co_tbl = page.split('<table class="switches commented-out">', 1)[1]
    co_tbl = co_tbl.split("</table>", 1)[0]
    assert re.search(
        r'<tr><td class="mono"( style="width:[^"]*")?>'
        r'#b2stbr_eir_src_nhist</td><td class="mono">1</td></tr>', co_tbl), \
        f"{name}: commented-out naming table row missing"
    # the Value columns align: both tables' first columns carry the
    # same explicit width (the widest name either table renders, ch
    # of the mono font + the shared cell padding)
    wpat = r'<td class="mono" style="width:([^"]+)">'
    w_main = re.search(wpat, main_tbl)
    w_co = re.search(wpat, co_tbl)
    assert w_main and w_co and w_main.group(1) == w_co.group(1), \
        f"{name}: naming table's Value column not aligned with the table above"
# and no other certified page carries the line
for r in runs:
    if r["name"] in aug:
        continue
    assert "Commented out in this deck" not in _page(r["name"]).read_text(), \
        f"{r['name']}: grey line without commented switches"
# the switch index page (switch -> runs) — one row per
# inverted_index key (rows carry anchor ids, so they are counted as
# '<tr id="' plus exactly one bare thead '<tr>' header), and both
# linkage needles.
sw_page_path = out / "site" / "switches" / "index.html"
assert sw_page_path.is_file(), "switch index page missing "
sw_page = sw_page_path.read_text()
n_sw = len(ss["inverted_index"])
sw_tbl = sw_page.split('<table class="switches" data-sort data-filter>', 1)[1].split("</table>", 1)[0]
assert sw_tbl.count('<tr id="') == n_sw, \
    f"switch index id-rows {sw_tbl.count('<tr id=')} != {n_sw} keys"
assert sw_tbl.count("<tr>") == 1, "switch index thead header rows != 1"
assert f'<tr id="b2tfnb_drift_style">' in sw_tbl, "anchor row missing"
# one pinned default per index row kind — the prose golden on
# b2tfnb_drift_style + the numeric b2mndr_ntim default, each ONCE per row
assert "documented default See description" in sw_tbl, \
    "switch index prose default missing (b2tfnb_drift_style)"
ntim_line = [l for l in sw_tbl.split("\n") if l.startswith('<tr id="b2mndr_ntim">')]
assert ntim_line and "documented default 1</span>" in ntim_line[0], \
    "switch index b2mndr_ntim documented default missing"
assert 'href="switches/index.html"' in idx, "catalog index missing switch link"
# + the THREE-SECTION shape: the release axis is REMOVED;
# no Releases section, no deltarun pages anywhere in the site, and
# no run page carries a release-history row.
assert '<h2><span class="sn">01</span>Runs</h2>' in idx, "runs section missing"
assert '<h2><span class="sn">02</span>Comparisons</h2>' in idx, \
    "comparisons section missing"
assert '<h2><span class="sn">03</span>Switch index</h2>' in idx, \
    "switch section missing"
assert "Release reports" not in idx, "the dormant release section leaked"
assert "deltarun" not in idx, "a deltarun link leaked onto the landing"
assert not (out / "site" / "deltarun").exists(), \
    "deltarun pages still emitted"
for r in runs:
    page = _page(r["name"]).read_text()
    assert "release history" not in page, \
        f"{r['name']}: release-history row on a dormant axis"
# the landing is the INVENTORY: closed count-bearing tree,
# navigating group labels, per-group facts + fingerprint, the dot
# legend, and — the certified shape being examples-only — the
# empty-state teacher.  NO family tables on the landing (they live
# on the group pages).
assert '<details class="r-grp" data-grp="example-runs">' in idx and \
    '<details class="r-grp" data-grp="example-runs" open>' not in idx, \
    "tree not closed"
assert '<details class="r-fam" data-fam=' in idx and \
    '<details class="r-fam" data-fam=' + '"example-runs/ITER_2588_drifts" open>' \
    not in idx, "families not closed"
# the open state is the USER'S: the class-based accordion ships in
# the page's own CSS and the persisting store rides the script
assert ".r-sec:not(.open) > .r-sub" in idx, "the user-open CSS rule missing"
assert ":has(a.here) > .r-sub" not in idx, \
    "the exclusive accordion CSS leaked back"
assert "catalog-rail-open" in idx, "the persisting open-state store missing"
# The section label NAVIGATES FIRST: the
# jump happens with the tree's state untouched, and only the click
# after the jump (the URL already at the section) closes
assert "the label NAVIGATES FIRST" in idx, \
    "the label-navigates-first rule missing"
# ARRIVALS ARE QUIET: the load-time opens
# (the store's apply, the here-ancestry, the fragment handoff) land
# without the disclosure animation; the user's own toggles keep it
assert "html.no-anim .rail .r-sub" in idx, \
    "the quiet-arrival CSS rule missing"
assert '<a class="r-lab" href="example-runs/index.html">' in idx, \
    "the group label is not a navigating anchor"
assert ('href="example-runs/ITER_2275_Donly_20MW/index.html">'
        in idx), "the family label is not a navigating anchor"
assert "· 5 families · 9 runs</span>" in idx, "group counts missing"
assert '<span class="n">5</span><span class="l">families</span>' in idx \
    and '<span class="n">9</span><span class="l">runs</span>' in idx, \
    "the inventory stat row missing"
assert 'class="grp-fp">analyses' in idx, "the fingerprint line missing"
assert 'class="vlegend"' in idx, "verdict-dot legend missing"
assert "it can carry yours" in idx, "the teacher missing on the examples-only shape"
assert "built at" not in idx, "a clock leaked into the proven shape"
assert '<h4 class="fam-h">' not in idx, "family tables still on the landing"
# The hierarchy: one group page per cataloged group
# (family blocks + ONE aggregating filter), one family page per real
# family (the base deck once + the member table), the backlink chain
# (landing <- group <- family <- run), and the vs-base delta's honest
# absence on the examples (their baserun decks carry no b2mn.dat —
# the switch layer is per-run in the public example runs)
n_fampg = 0
seen_fams = set()
for r in runs:
    parts = r["name"].split("/")
    gp = out / "site" / parts[0] / "index.html"
    assert gp.is_file(), f"missing group page: {parts[0]}"
    assert 'data-filter-scope' in gp.read_text(), \
        f"group filter missing: {parts[0]}"
    if len(parts) > 2 and "/".join(parts[:2]) not in seen_fams:
        seen_fams.add("/".join(parts[:2]))
        fp = out.joinpath("site", *parts[:2], "index.html")
        assert fp.is_file(), f"missing family page: {'/'.join(parts[:2])}"
        fp_html = fp.read_text()
        assert "<h2>Family base deck</h2>" in fp_html, \
            f"family page missing base anchor: {'/'.join(parts[:2])}"
        assert f'href="../../{parts[0]}/index.html"' in fp_html, \
            f"family page missing group backlink: {'/'.join(parts[:2])}"
        n_fampg += 1
assert n_fampg == 5, f"family pages {n_fampg} != 5"
assert "Vs family base" in run, "run page missing vs-base section"
assert "carries no b2mn.dat for the switch layer" in run, \
    "the examples' honest switch-layer absence missing"
assert "<h2>Input deck</h2>" not in run, \
    "the deck block still renders on run pages (lives on the family page)"
assert 'href="../index.html">family page' in run, "run page family link missing"
# The comparisons' TWO HOMES:
# the landing's Comparisons section carries the counts + the rule +
# a LIGHT DECK INDEX (one link per deck-carrying family, exactly
# n_decks of them) + the recorded pairs; the rail's comparisons
# children stay recorded-pairs-only (none in the certified shape, so
# exactly TWO r-sub blocks stand: runs + switches) while each
# deck-carrying family carries its own A/B ITEM inside the runs tree;
# the family pages state the qualified h1 + their comparison block
# (deck link, or the skipped reason); the deck-carrying comparison
# pages mark their OWN A/B item in the rail and carry the lineage
# crumb; the switch surfaces state their scope and the landing's
# switch line agrees with the artifact's own counts
assert "Two homes" in idx and ("If you chose the pair, it's here; if the "
    "family made it for you, it's there.") in idx, "two-homes rule missing"
n_decks = sum(1 for c in comps if c.get("deck"))
n_pairs = sum(1 for c in json.loads((out / "index.json").read_text())
              .get("recorded_comparisons", []) if c.get("deck"))
assert f"{n_decks} family decks · {n_pairs} recorded pair" in idx, \
    "comparisons counts line missing"
assert idx.count('href="comparisons/') == 2 * n_decks, \
    "deck links on the landing != two per deck (the light deck index + " \
    "the rail's own A/B items)"
assert idx.count(">A/B comparison</a>") == n_decks, \
    "the rail does not carry one A/B item per deck-carrying family"
# the comparisons section's children are the RECORDED pairs alone; the
# reference set carries its own committed pair (data/recorded-
# comparisons.json) so the section demonstrates itself — runs and
# switches always carry children, comparisons exactly when pairs stand
assert idx.count('<div class="r-sub">') == 2 + (1 if n_pairs else 0), \
    "the rail's sub-blocks != runs + switches (+ comparisons when pairs " \
    "stand)"
if n_pairs:
    pair_page = (out / "site" / "compare"
                 / "example-runs__ITER_2588_drifts__run_with_drifts__vs__"
                   "example-runs__ITER_2588_drifts__ramping_drifts"
                 / "index.html")
    assert pair_page.is_file(), "the reference pair's page missing"
    pp = pair_page.read_text()
    assert "run_with_drifts" in pp and "ramping_drifts" in pp
    assert "rode different code" not in pp, \
        "both-None stamps must not render a code-delta line"
    for side in ("run_with_drifts", "ramping_drifts"):
        rp = out.joinpath("site", "example-runs", "ITER_2588_drifts", side,
                          "index.html").read_text()
        assert "recorded A/B comparison vs" in rp, \
            f"the reference pair's member backlink missing: {side}"
    assert ("Recorded pairs (catalog compare)" in idx
            and "example-runs/ITER_2588_drifts/run_with_drifts vs "
            "example-runs/ITER_2588_drifts/ramping_drifts" in idx), \
        "the landing's recorded-pairs table missing the reference pair"
for c in comps:
    fam = c["run_family"]
    group, _, fam_name = fam.partition("/")
    fam_page = out.joinpath("site", group, fam_name, "index.html").read_text()
    assert f"<h1>{fam}</h1>" in fam_page, \
        f"family page h1 is not the group-qualified name: {fam}"
    assert "<h2>Family A/B comparison</h2>" in fam_page, \
        f"family page comparison block missing: {fam}"
    if c.get("deck"):
        cpage = (out / "site" / "comparisons" / fam / "index.html").read_text()
        assert '<span class="c-here" title="A/B comparison" ' \
            'aria-current="page">A/B comparison</span>' in cpage, \
            f"comparison page crumb tail missing: {fam}"
        assert 'class="r-c here" aria-current="page" title=' in cpage, \
            f"comparison page does not mark its own A/B item: {fam}"
        assert 'href="../../comparisons/' in fam_page, \
            f"family page deck link missing: {fam}"
    else:
        assert "not generated:" in fam_page, \
            f"skipped deck's honest note missing from its family page: {fam}"
assert 'href="../../../example-runs/ITER_2171_D%2BHe%2BBe%2BNe/index.html"' \
    in (out / "site" / "comparisons" / "example-runs"
        / "ITER_2171_D+He+Be+Ne" / "index.html").read_text(), \
    "the 2171 comparison page's family backlink missing"
assert "One ledger over every cataloged run" in sw_page, \
    "switch page scope statement missing"
# the switch page sits ONE under the site root: its run links carry
# the depth-1 prefix (the depth-3 run-page prefix climbed two levels
# ABOVE the site — every run link 404'd under file://; caught live by
# an href sweep, shipped broken since the multifolder
# rework)
assert 'href="../example-runs/' in sw_page, \
    "switch page run links lost their depth-1 prefix"
assert 'href="../../../' not in sw_page, \
    "a depth-3 prefix leaked back into the switch page"
sc = ss["counts"]
assert (f"{sc['distinct_switches_set']} switches over {sc['runs']} runs,"
        in idx), "landing switch counts line disagrees with the artifact"
print(f"structural OK: {len(runs)} manifests, pages aligned, 2275 markers present, "
      f"{len(deck_files)} deck manifests linked, {n_wallfig} wall figures + "
      f"{n_wallnote} wall notes, {n_spark} sparkline strips, "
      f"{n_diff} comparison decks, switchsets for {len(ss['runs'])} runs, "
      f"switches sections on {len(runs)} run pages, switch index {n_sw} rows, "
      f"three-section landing (runs/comparisons/switches), closed tree, "
      f"teacher + legend + inventory pinned, release axis removed, "
      f"hierarchy: 1 group + {n_fampg} family pages + backlinks + delta, "
      f"two homes: {n_decks} decks indexed + railed under their families "
      f"+ rule pinned + {n_pairs} recorded pair(s) incl. the reference "
      f"pair's own")
EOF
then
  echo "FAIL: structural QC failed"
  exit 1
fi

echo "PASS: catalog expected-manifest + structural"
