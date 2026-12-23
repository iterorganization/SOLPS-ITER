---
name: solps-iter
description: How to set up, build, run, debug and modify a SOLPS-ITER installation (B2.5 fluid code coupled to the Eirene Monte Carlo neutral code), for both the structured (standard) and unstructured (wide/extended grids, WG) code versions. Use when working anywhere inside a SOLPS-ITER tree ($SOLPSTOP) or in a SOLPS-ITER run directory, when compiling SOLPS-ITER, launching or inspecting b2run/b2mn runs, fetching reference examples, or editing B2.5/Eirene/Carre/DivGeo source.
---

# SOLPS-ITER agent guide

Generic, site-independent notes for agents working with a SOLPS-ITER
installation. They complement, and do not replace:

- `$SOLPSTOP/CONTRIBUTING.md` — the binding rules for any code change
  (branches, pull requests, required documentation updates, coding style).
- `$SOLPSTOP/modules/Eirene/coding_rules.md` — Eirene's own coding rules
  (naming, formatting, module usage), on top of `CONTRIBUTING.md`.
- `$SOLPSTOP/doc/solps/solps.tex` — the user manual (installation,
  scripts, every input switch, b2plot). `grep` it rather than guessing.
- `$SOLPSTOP/modules/B2.5/src/documentation/b2input.xml` — authoritative
  list of `b2mn.dat` / `b2.*.parameters` switches with defaults.

Keep local implementation details (site, machine, compiler, module
versions, library paths) only in the `SETUP/*.$HOST_NAME.$COMPILER` files
and the `modules/<module>/config/config.$HOST_NAME.$COMPILER` files, never
elsewhere in the code. Purely personal settings (usernames, private
scratch locations, one-off tweaks) go in the non-versioned `*.local`
variants of those files and are never committed.

## 1. What SOLPS-ITER is

Tokamak edge-plasma simulation suite. Main components:

| Component | Role | Location |
|---|---|---|
| B2.5 | 2D multi-fluid plasma solver (Fortran) | `modules/B2.5` (submodule) |
| Eirene | Monte Carlo kinetic neutrals / radiation | `modules/Eirene` (submodule) |
| Carre / Carre2 | Grid generators (Carre2: wide grids) | `modules/Carre`, `modules/Carre2` (submodules) |
| DivGeo | Geometry / boundary-condition editor (GUI) | `modules/DivGeo` (submodule) |
| Uinp, Triang | Eirene input builder, triangular mesh for Eirene | plain directories |
| amds, fxdr, Sonnet-light, solps4-5 | Atomic data, XDR I/O, legacy code | plain directories |
| adas | AMNS-ADAS atomic data (restricted; OpenADAS fallback) | `modules/adas` (submodule) |

Components exchange data **only through files** (`b2f*`, `fort.*`,
`*.nc`, `b2*.dat`, `b2.*.parameters`), never in memory, except B2.5↔Eirene
inside the coupled `b2mn.exe`.

Files inside a submodule must be staged/committed inside that submodule
(`git -C modules/B2.5 ...`); plain directories are committed from the top
level. Check `.gitmodules` for the actual list in the tree at hand.

### Structured vs unstructured (wide grids, WG) versions

Identify which one you are in before doing anything:

```sh
git -C $SOLPSTOP branch --show-current      # WG: feature/wg-release, wg_workflow, ...
ls $SOLPSTOP/modules/Carre2 2>/dev/null      # present only in WG trees
ls $SOLPSTOP/doc/solps/unstructured.tex      # WG manual chapter
```

| Aspect | Structured (develop / master / release/x.y.z) | Unstructured / WG |
|---|---|---|
| B2.5 mesh | Logically rectangular `(ix,iy)`, guard cells at `-1` and `nx`/`ny` | Unstructured finite volumes: cells `iCv`, faces `iFc`, vertices `iVx` (`nCv`, `nFc`, `nVx`; connectivity `fcCv`, `fcVx`) extending to the real wall |
| Grid generator | Carre (`carre`), or Sonnet/other via DivGeo | Carre2 (`carre2`, `traduit-carre2-b2`), optionally GOAT/TIARA (`traduit.out.b2us`) |
| Eirene interface | SOLPS-ITER coupling | `SOLPS_WG` coupling (`modules/Eirene/src/interfaces/couple_SOLPS_WG/`) |
| Radial BCs | Needed at the outer grid boundary (leakage / decay lengths) | Mesh reaches the wall; ad hoc radial BCs largely unnecessary |
| Inputs | `b2mn.dat`, `b2.*.parameters` | Same, plus `b2us.*.parameters`; `fort.33` must use `NTRFRM=1` |
| Examples | `runs/examples/<name>` | `runs/examples/<name>`; recommended test case `COMPASS_16515_1150ms_D_drift_AFN`, others mostly `*_WG`. Typically a `baserun/`, a `convert*/` directory (structured → WG conversion) and one or more run directories |
| Update script | `solps-iter_update` / `_develop` / `_X.Y.Z_release` | `solps-iter_update_wg_release` (stable) / `_wg_workflow` (fast-moving) |

Rules of thumb:
- Do not port code mechanically between the two: structured `(ix,iy)`
  neighbour logic (`leftix`, `topiy`, ...) has no direct equivalent in the
  WG face-based loops, and vice versa.
- Converting a structured case to WG: run `b2us` in a `convert/`
  directory next to the run (produces `b2fgmtry_us`, `b2fstati_us`,
  `b2us.*.parameters`), then `import_files_from_convert_wg` from the new
  run directory. See `doc/solps/unstructured.tex` ("Converting structured
  cases") and the WG examples' `convert/` directories.
- WG grid creation: `DivGeo → carre2 → traduit-carre2-b2 → b2ag → ...`;
  `reset_structure_for_carre2` prepares the structure files.
- Branch targets differ. The top level and B2.5 use `feature/wg-release`,
  and the submodules track their own WG branches: at the time of writing
  Carre2 `feature/Carre2_wg_release`, DivGeo `feature/wg_release`, Eirene
  `SOLPS_develop` (check `.gitmodules` in the WG tree). Build Carre2 with
  `make carre2`. Never retarget a WG change at `develop` or the reverse
  without being asked; `CONTRIBUTING.md` explains how to propose a change
  for several branches.

## 2. Environment

SOLPS-ITER is driven from **tcsh**. Every session (and every
non-interactive command) needs the environment:

```csh
tcsh
cd $SOLPSTOP            # top of the installation
source setup.csh [<COMPILER>]   # e.g. gfortran, ifort64, nag_f90, pgf90
```

`setup.ksh` exists for bash/ksh (useful for CI / graphics-less use) but
does not cover every feature of `setup.csh`.

What it does: detects `HOST_NAME` (`whereami`) and `COMPILER`
(`default_compiler`), loads `SETUP/setup.csh.$HOST_NAME.$COMPILER` then
the optional `...local` override, and sets `SOLPSTOP`, `SOLPSLIB`,
`SOLPSWORK`, `PATH` (scripts and executables), aliases (`sbr` = go to run
area, `ssc2` etc.).

### Running non-interactively (how an agent should do it)

Agents usually run one-shot shells. Use:

```sh
tcsh -c 'setenv SOLPSTOP_FORCE /path/to/SOLPS-ITER; \
         setenv SOLPS_HOST_NAME_FORCE <HOST>; \
         cd $SOLPSTOP_FORCE; source setup.csh <COMPILER>; \
         cd /path/to/run; b2run b2mn >& run.log'
```

- Force `SOLPSTOP_FORCE` (and `SOLPS_HOST_NAME_FORCE` / `SOLPS_COMPILER_FORCE`
  if auto-detection is unreliable): `setup.csh` otherwise re-derives them
  from `$PWD`, and a `cd` after the `source` is too late.
- **Make sure both `HOST_NAME` and `COMPILER` are defined** for any SOLPS
  work (check with `echo $HOST_NAME $COMPILER`; if needed use
  `setenv SOLPS_HOST_NAME_FORCE <HOST>` and `source setup.csh <COMPILER>`
  or `setenv SOLPS_COMPILER_FORCE <COMPILER>`). Never `source setup.csh`
  without a compiler argument from inside a csh script that was itself
  called with arguments: `setup.csh` takes the caller's `$1` as `COMPILER`.
  A wrong or empty `COMPILER` creates stray `scripts/$HOST_NAME.<junk>`
  directories (e.g. `scripts/ITER./...`) in the installation, and these
  must not be created.
- **Check what is already loaded** (`echo $COMPILER $HOST_NAME $SOLPSTOP`)
  before building. The shell you were started from may already carry a
  SOLPS environment for a different compiler.
- **Do not switch compilers on top of an existing environment.** Cached
  environment files (`SETUP/setup.csh.*.env.local.$USER`) store only a diff,
  so libraries of the previous compiler (e.g. NAG, MKL) can leak into the
  link line and produce undefined-symbol link errors. Start from a clean
  environment instead, e.g.
  `env -i HOME=$HOME USER=$USER LOGNAME=$LOGNAME TERM=dumb PATH=/usr/bin:/bin tcsh -c '...'`
  (on module-based HPC systems you may need to keep the `module` init
  variables), or a batch job submitted with a clean environment
  (`sbatch --export=NONE` on SLURM).
- `source SETUP/debug` / `SETUP/nodebug`, `SETUP/openmp` / `noopenmp`,
  `SETUP/mpi` / `nompi` switch `PATH` between executable flavours.

### tcsh pitfalls (scripts and one-liners)

- An unmatched glob aborts the whole command, and in a non-interactive
  script the rest of the script too (`rm -f foo_*` → `No match.`).
  Put `set nonomatch` at the top, or test first.
- `2>/dev/null` inside backticks is illegal (`Ambiguous output redirect`):
  use `` `sh -c 'cmd 2>/dev/null'` ``.
- `$status` is overwritten by every command: save it immediately
  (`set rc = $status`).
- `>&` redirects stdout+stderr; there is no `2>&1`.
- In bash/ksh scripts sourced by SOLPS (`setup.ksh`), use `export`, not
  `setenv`.

## 3. Installation types

### First installation (any system)

```sh
git clone git@github.com:iterorganization/SOLPS-ITER.git   # or https (read-only)
cd SOLPS-ITER && git submodule init && git submodule update
tcsh; source setup.csh [<COMPILER>]
first_setup            # once per file space: creates missing config.$HOST.$COMPILER files
switch_to_master       # or solps-iter_update_develop / solps-iter_update_wg_release
```

- The installation path must not contain `.debug`, `.mpi`, `.openmp`,
  `.ig`, `.tgt`, `.adj` or `.hess_tgt` (scripts parse these suffixes).
- Without access to the restricted AMNS-ADAS repository, the scripts fetch
  equivalent OpenADAS/Zenodo data instead.
- Eirene is distributed under its own licence (`modules/Eirene/EPL.pdf`);
  respect it when redistributing.
- After an update that moves/renames files, the first build may fail:
  start a fresh shell, rerun the update script, and if needed `make clean`.

### Laptop / workstation (hosts `LINUX`, `DARWIN`)

- Compiler is `gfortran`. Supported: Linux (e.g. Ubuntu, also WSL2 on
  Windows) and macOS, x86_64 and arm64.
- Install the libraries with `install_dependencies` (Conda-based on Linux;
  on macOS first install XQuartz, Homebrew, MacPorts and Python). Optional:
  `install_imas` for a local IMAS stack. `SETUP/easybuild-local.sh`
  reproduces a cluster-equivalent EasyBuild toolchain.
- Typically few cores and limited memory: prefer `make solps_nox` (no X
  graphics) if no X server, build with `-j` = cores, run small cases
  (standalone B2.5, slab test, coarse grids) and OpenMP rather than MPI.
- Runs are launched directly (`b2run ...`) or with `localsubmit` /
  `darwinsubmit` (background via `batch`). Keep run directories outside the
  source tree if disk is shared with builds (use a `SOLPSTOP` file, §5).

### HPC cluster

- Host recognised by `whereami`. All site-specific settings live in
  `SETUP/setup.csh.$HOST_NAME.$COMPILER` (module loads, environment),
  `SETUP/config.$HOST_NAME.$COMPILER` (library paths, link flags) and the
  per-module `modules/<module>/config/config.$HOST_NAME.$COMPILER` files.
  For a new site, create these (copy a similar site; `first_setup` creates
  missing module config files) rather than adding site logic anywhere else
  in the code, and contribute them via a PR. Personal tweaks go in the
  corresponding `*.local` files.
- Build on a compute node or with enough cores; interactive/login nodes may
  have 1 CPU and strict limits. Template build jobs: `scripts/SLURM.*_compile`.
- Submit runs with the site script (`itersubmit`, `marconisubmit`,
  `mpcdfsubmit`, `sgesubmit`, `localsubmit`, ...; list in the manual
  section on `b2run`). They wrap `runs/SLURM.<site>` / `QSUB.<site>`
  templates; `_loop` variants resubmit until the run ends. For a new site,
  copy and adapt a `*submit` script and its `runs/SLURM.*` template.
- Use the site's scratch/work filesystem for runs and large logs, not the
  home directory, and not `/tmp` on shared nodes.

### Central (multi-user) installation

One administrator-maintained, possibly read-only `$SOLPSTOP`; each user has
a run area `$SOLPSWORK`.

- In the central `SETUP/setup.csh.local` (manual: "Using a central
  installation"):
  ```csh
  setenv SOLPSWORK /home/$USER/solps-runs     # site choice
  alias sbr 'cd ${SOLPSWORK}'
  echo $SOLPSTOP >! $SOLPSWORK/SOLPSTOP
  if (-e $SOLPSWORK/setup.csh.local) source $SOLPSWORK/setup.csh.local
  setenv SOLPS_CENTRAL "yes"
  ```
- With `SOLPS_CENTRAL` set, `dg`, `carre`/`carre2`, `triang` store meshes
  under `<device>/$USER`. The admin runs `add_central_device` for each
  device so those directories are group-writable.
- The admin must `source setup.csh` for **every** supported host/compiler
  combination while the tree is still writable (it creates links under
  `scripts/`); afterwards missing links cannot be created.
- `SETUP/setup.csh.$HOST.$COMPILER.pre` can set e.g.
  `SOLPS_DISABLE_ENV_CACHE 1` when users cannot write the env cache.
- As an agent on a central installation: **do not build or edit in the
  central tree.** Work in `$SOLPSWORK` runs; for code changes, use a
  personal clone.

## 4. Building

Always from `$SOLPSTOP`, after sourcing the setup:

```sh
# Graphics build (X11: DivGeo, Carre, b2plot graphics, ...)
make prereqs                # sequential, once: version headers, object lists, dependency (.d) files
make -j$(nproc) solps

# No-graphics build (no X11 libraries: CI, batch nodes, headless machines)
make prereqs_nox
make -j$(nproc) solps_nox

make b25eirene              # coupled B2.5+Eirene only (what most runs use)
make b25                    # standalone B2.5 only
```

**Match the prerequisites to the build type:** `make prereqs_nox` is only
for no-graphics (`*_nox`) builds; graphics builds need `make prereqs`.
A single generic `make prereqs` (or `make prereqs_nox`) prepares all the
parallel flavours at once: standalone and coupled B2.5/Eirene in serial,
OpenMP, MPI and OpenMP+MPI variants, plus the `USE_IMPGYRO` coupled
variant. OpenMP sets are skipped when the compiler is ifx, and MPI sets
when `NO_MPI` is defined. There is no need to run it once per flavour
before `make b25eirene_openmp`, `make solps_mpi`, etc. Debug flavours are
not included: use `make prereqs_debug` or `make prereqs_nox_debug`
respectively.

Suffixes combine: `_debug`, `_openmp`, `_mpi`, `_nox` (e.g.
`b25eirene_openmp_debug`). `make MAKE_OPTIONS=-jN target` parallelises only
sub-makes (safer); a bare `make -jN` needs the matching `prereqs*` target
to have been run first.

Executables land in `modules/B2.5/builds/<flavour>.$HOST.$COMPILER[.openmp][.mpi][.debug]/`
where `<flavour>` is `standalone` or `couple_SOLPS-ITER`. **A run coupled to
Eirene uses the `couple_SOLPS-ITER.*` executable.** `make b25_debug`
only rebuilds the standalone debug tree; after editing B2.5 for a coupled
run, rebuild `b25eirene[_debug|_openmp|...]`, and check the `b2mn.exe`
timestamp against your edit if a fix seems to have no effect.

Build-system notes:
- `modules/Triang` is always built serially (`-j1`) whatever the top-level
  `-j`, because its `makedepend` dependencies miss Fortran `USE` ordering.
- The NetCDF utilities (`nc_reduce`, `nc2text_simple`) go to
  `scripts/${TOOLSHORT}/` and their debug builds to
  `scripts/${TOOLSHORT}.debug/`; `SETUP/debug` / `nodebug` switch between
  them on `PATH`. In the top-level `Makefile`, `NC_EXE_DIR` must stay the
  non-debug path (no `${EXT_DBG}`), and `b25%_debug` / `solps%_debug` depend
  on both executable sets, to avoid a parallel race on the shared
  `standalone.*` object directory. Do not "simplify" this.
- Eirene is built with CMake; `modules/Eirene/src.local/CMakeLists.txt`,
  if present, is included by `modules/Eirene/src/CMakeLists.txt` for
  local-only build rules.

Compiler notes:
- Code must build warning-free with Intel, GNU, NAG, NVIDIA/PGI and Cray.
- OpenMP builds are known to work with gfortran and classic ifort (Intel
  2021); not with ifx. Prefer gfortran for `*_openmp` targets unless the
  site says otherwise.
- After a failed link with undefined compiler-runtime symbols
  (`for_*`, `__intel_*`, `_gfortran_*`), suspect a mixed environment (§2),
  not the code.

## 5. Running cases

### Run-directory anatomy

A case is usually a `baserun/` (geometry and shared data) plus one or more
sibling run directories that symlink to it:

- `baserun/`: `b2fgmtry` (geometry), `b2fpardf` (default parameters),
  `b2frates` (atomic rates), `b2fstati` (initial state) with their
  `b2a?.dat` inputs; Eirene mesh files `fort.30`, `fort.33`, `fort.34`,
  `fort.35`; `mesh.extra`.
- run directory: `b2mn.dat` (run control), `b2.*.parameters`
  (boundary, transport, neutrals, numerics, sources...), `input.dat`
  (= `fort.1`, Eirene input) or `eirene*.input.json` (JSON Eirene input),
  `b2fstati` (initial state, usually a copy of a previous `b2fstate`).
- outputs: `b2fstate` (final state, restart file), `b2fplasma` (plasma
  solution, binary; standard output, always produced), `b2mn.prt` (run
  printout), `run.log` (stdout, can be huge), `b2time.nc`, `b2tallies.nc`,
  `fort.44`/`fort.46` (Eirene results), `balance.nc`.
- optional: `b2fplasmf`, the ASCII formatted version of `b2fplasma`. It is
  not a standard output; create it on request with `b2run b2uf` (`b2fu`
  converts back).

**`b2fstate`, `b2fplasma`, `b2fstati` and `b2mn.prt` are results, not
temporary files.** Do not delete or overwrite them unless the user asked for a
fresh start.

### Program sequence

```
b2ag → b2ah → b2ai → b2ar → b2mn → b2yp / b2plot / ...
(geometry) (params) (init state) (rates) (solver) (postprocessing)
```

`b2run <prog> [<prog> ...]` runs them through `$SOLPSTOP/runs/Makefile`,
which rebuilds prerequisites by **timestamp**. Out-of-order timestamps make
`b2run` silently regenerate `b2fgmtry`/`b2fstati` etc.:

- `correct_baserun_timestamps` (in the case directory) after copying,
  untarring or `git checkout` of a case.
- `touch b2fstati` before `b2mn` if you want the run to start from it.
- `b2run -n <prog>` is a dry run: shows what make would do. Use it first.

Useful `b2run` options: `-s` (B2.5 standalone, no Eirene), `-t N` (OpenMP
threads), `-m "mpiexec -np N"` (MPI), `-d <debugger>`, `-o "<options>"`.
Without a debugger name (`b2run -d b2mn`, or `-d` followed by another
option), `b2run` uses the debugger named in the `DBX` environment
variable. A debugger name given after `-d` must be a single word: a
debugger command with options or spaces
(e.g. `-d "gdb -batch -x cmds.gdb --args"`) breaks `b2run`'s argument
parsing (`set: Variable name must begin with a letter.`) and nothing runs.
Put the command in an executable wrapper script and pass its path instead,
for example for a non-interactive gdb session in a batch job:

```sh
cat > gdbwrap <<'EOF'
#!/bin/sh
exec gdb -q -batch -x /abs/path/cmds.gdb --args "$@"
EOF
chmod +x gdbwrap
b2run -d /abs/path/gdbwrap b2mn >& run.log
```

The program runs inside `b2mn.exe.dir/`, so give absolute paths for the
wrapper and the gdb command file. `-d` always uses the debug executables
(it sources `SETUP/debug` if debug mode is not already on).

Programs run inside `<prog>.exe.dir/`, which the Makefile removes at the
end once it has moved the known output files out. A leftover
`<prog>.exe.dir` therefore does not by itself mean failure: it may still be
running or have failed, but after a successful run it can also remain
because it holds optional files the Makefile does not handle. Look at its
contents before concluding anything, and do not delete it blindly: those
files may be wanted.

Typical restart of an existing coupled case:

```sh
cd <run dir>
correct_baserun_timestamps   # if files were copied
setup_baserun_eirene_links   # or setup_baserun_eirene_json_links / setup_baserun_B25_links (standalone)
cp b2fstate b2fstati         # continue from the last state, or: touch b2fstati
b2run -n b2mn                # dry run: must NOT show b2ai being rerun
b2run b2mn >& run.log        # or b2run -s b2mn for standalone B2.5
```

**Before every restart, `b2fstati` must be the newest file among its
prerequisites** (`b2fgmtry`, `b2ai.dat`, `b2ag.dat`, including the
`baserun/` copies they link to), either because you just copied a recent
`b2fstate` onto it or because you `touch`ed it. Otherwise `runs/Makefile`
considers it out of date, reruns `b2ai`, and silently overwrites it with
a fresh, flat initial state: the run then restarts from scratch and all
previous convergence is lost. Check with `b2run -n b2mn` that `b2ai` is
not going to run.

**Rerunning from the same Eirene state.** At the start of every coupled
`b2mn` run, `save_initial_files` copies the Eirene restart files
(`fort.10`–`fort.15`, `fort.44`, `fort.46`) and the `*.nc` files to `*.i`.
Every run, including a failed one, then rewrites `fort.*` when it ends. To
repeat a run from exactly the same initial state, for example to reproduce
a failure or to compare builds (optimised and debug, or different
compilers), run `recover_initial_files` in the run directory first: it
copies the `*.i` files (and `tracing/*.i`) back. It uses `cp -i`, so in a
batch job or any shell without a terminal pipe answers into it
(`yes | recover_initial_files`), otherwise nothing is restored. A run
directory copied after a run started from that run's end state, not its
start state, unless `recover_initial_files` is used.

Run control lives in `b2mn.dat`, e.g. `'b2mndr_ntim'` (number of time
steps), `'b2mndr_dtim'` (time step), `'b2mndr_elapsed'` / `'b2mndr_cpu'`
(wall/CPU time limits), `'b2mndr_savecpu'`, `'b2mndr_b2time'`. Unknown or
misspelt switches are listed at the end of `b2mn.prt` as not recognised;
check that list after changing inputs.

Stopping cleanly: `touch b2mn.exe.dir/.quit` — the run finishes the current
iteration and writes all outputs. Killing the process loses them.

Checking success: `b2run` returns make's exit status, but the `b2mn` line
in `runs/Makefile` ignores errors. Use the scripts in `$SOLPSTOP/scripts`,
run from the run directory:

- `b2fstate_OK` prints `yes` if `b2fstate` exists and is complete (at
  least as many lines, bytes and `*cf` records as `b2fstati`, or
  `../baserun/b2fstati`, and more than 10 `*cf` records), otherwise `no`.
- `b2fstate_OK_bool` is the same test as an exit status (0 = OK, 1 = not
  OK), for scripts: `b2fstate_OK_bool && echo run OK`.

They detect a missing or truncated `b2fstate`, not whether it is from the
latest run. So also check that `b2mn.prt` ends with
the final diagnostics table, `b2fstate` is newer than the start time, and
`run.log` has no `forrtl`/`Fortran runtime error`/`xerrab` messages. A
leftover `b2mn.exe.dir` is only a hint: if it still contains the
executable's main outputs (`b2fstate`, `b2mn.prt`), the run did not
finish normally; if it only holds optional extra files, the run may well
have succeeded.

### Run directories outside `$SOLPSTOP/runs`

`b2run` finds the installation via `determine_SOLPSTOP`:
1. `$SOLPSTOP_FORCE`;
2. a file named `SOLPSTOP` in the current or any parent directory, whose
   content is the installation path;
3. `$SOLPSTOP`;
4. `$PWD` with `/runs/...` stripped.

So for runs elsewhere: `echo $SOLPSTOP > /my/runs/SOLPSTOP` once at the top
of the run tree.

### Reference examples

Small, version-controlled parts live in `$SOLPSTOP/runs/examples`; full
cases are on Zenodo (community `solps`), referenced by `*.tar.gz.md5` files.

```sh
cd $SOLPSTOP/runs/examples      # or $SOLPSWORK if set up for it
make help                       # lists fetchable examples
make <example>                  # downloads <example>.tar.gz, checks its MD5 sum, unpacks it
make check                      # re-verify downloaded *.tar.gz, deleting mismatches
make clean                      # delete downloaded *.tar.gz (realclean: also the example dirs)
```

A download whose MD5 sum differs from the stored `<example>.tar.gz.md5` is
deleted and not unpacked: the Zenodo record and the `.md5` file disagree.
Report it; do not edit the `.md5` file to match the download.

Then in the case: `correct_baserun_timestamps`, set up database links
(`setup_baserun_eirene_links` / `_json_links`), `touch b2fstati`, run. The
`run_*_test` scripts inside each example show the exact commands used by
CI. Good starting points:
- smallest/fastest: `test_slab_ortho_standalone` (B2.5 standalone);
- coupled tokamak: `AUG_16151_D` (has standalone, coupled, fluid-neutral
  variants);
- WG trees: the recommended test case is currently
  `COMPASS_16515_1150ms_D_drift_AFN`. It is a coarse (48x24) unstructured
  pure-D COMPASS case, with a fluid run with drifts and Advanced Fluid
  Neutrals (`run_AFN_drift`) and kinetic Eirene runs (`run_kin_CI`,
  `run_kin_mpi`). See its `README.txt`. The `*_WG` cases (`AUG_16151_SN_WG`,
  `JET_80295_Lim_WG`, ...) are further examples.

`runs/examples/b2mn.dat.*` hold switch sets to reproduce older physics
models (4.3, 5.0, 5.2) and recommended drift settings. The
SOLPS-Tutorials repository (github.com/iterorganization/SOLPS-Tutorials)
has step-by-step tutorials.

### Tests / CI

`scripts/SOLPS-ITER_CI_test`, `_CI_GNU_test`, `_debug_CI_test`,
`_MPI_CI_test`, `_OpenMP_CI_test`, `_OpenMP_MPI_CI_test`: build and run reference examples, then
compare with `modules/B2.5/src/test/run_checks*.sh`. Most of their run
time goes into compiling the code builds they need; the test cases
themselves take a few minutes at most. Because they compile and need a fair
amount of disk, run them on a copy of the tree in a scratch area (or in a batch job
with a clean environment), not in the user's working tree.
OpenMP results must match between 1 and N threads within the tolerance the
checks use.

## 6. Editing code

**Before changing any code, read and follow `$SOLPSTOP/CONTRIBUTING.md`.**
It holds the binding rules for contributions: pull requests that break
them are delayed or declined. It covers target branches, fast-forward
merges, the documentation and converter updates required in the same
commit/PR, portability, coding style, and Eirene-specific requirements.
For Eirene, also follow `modules/Eirene/coding_rules.md` and
`modules/Eirene/CONTRIBUTING.md`. Highlights (not a substitute for those
files):

- Every change must compile, without warnings, before committing. If it
  touches preprocessor switches, test with them both on and off. Ideally
  test with more than one compiler.
- A new optional input/output file must not make the run `Makefile`s
  report any error, whether the file is present or not. Update the
  `Makefile`, submission scripts and documentation in the same commit.
- Commits that change results obtained with default settings start with
  "Changes default behaviour".
- B2.5 precision `0.0_R8`/`_R4`; Eirene `_DP`/`_SP`. No bare `stop`:
  B2.5 uses `xerrab(msg)` (always aborts) / `xertst(cond, msg)` (aborts if
  `cond` is false); Eirene uses `EIRENE_EXIT_OWN`.
- `.F`/`.F90` are preprocessed; `.f`/`.f90` are not.
- New switches: `b2input.xml` (tabs), the manual, conversion rules in
  `b2yt`/`b2sxdr` if species/grid-dependent. `b2cdci.F`/`b2cdcn.F` are
  generated: do not edit.
- New B2.5 module: register in `src/modules/.new_modules`.
- I/O file format change (`b2mod_version.F`) needs ITER RO approval.
- Eirene: modules `eirmod_*`, routines `eirene_*`, derived types
  `ei_*_t`, camelCase variable names, Fortran keywords in capitals,
  `IMPLICIT NONE`, `USE ..., ONLY:`, explicit `INTENT`, no `COMMON` or
  `GOTO`, 132-character lines (`findent` formatter). Avoid OOP features
  (abstract types, deferred bindings) in solver paths, which the TAPENADE
  algorithmic-differentiation tool cannot handle.
- Eirene changes beyond the SOLPS-ITER interface must keep the other Eirene
  interfaces working (Eirene has its own CI). Merges to official Eirene
  branches need a `CHANGELOG.md` entry and a consistent `version.txt`; the
  `pre-commit` hook in `modules/Eirene/hooks` (enable with
  `git config core.hooksPath hooks` in the Eirene submodule) checks this.
- Local override directories are not version-controlled and must never be
  committed: `modules/B2.5/src.local/` (extra sources),
  `modules/B2.5/src/modules.local/`, `modules/B2.5/src/include.local/`,
  `modules/Eirene/src.local/`, and `SETUP/*.local` / `config/*.local`
  files. Fix the canonical sources instead; use these only for workarounds
  too specific for the main tree.
- `.gitmodules` may be edited locally to choose submodule branches, but
  must not be committed: run `git update-index --skip-worktree .gitmodules`
  after editing it.
- Five components are real submodules in the standard tree
  (`modules/B2.5`, `Carre`, `DivGeo`, `Eirene`, `adas`; WG trees add
  `Carre2`); the others are plain directories. Stage and commit submodule
  files inside the submodule (`git -C modules/B2.5 add ...`), plain ones
  from the top level.
- Do not commit or push unless asked. A change spanning the top level and
  submodules needs a pull request in each submodule concerned; the
  top-level pull request does not need to update the submodule pointers,
  which the ITER RO does on merging.

### OpenMP (Eirene and B2.5)

- Shared accumulation arrays written from routines called inside a parallel
  region are protected with `!$OMP ATOMIC` (guarded by
  `#if defined(USE_OPENMP) || defined(USE_EXT_OPENMP)`), not with a
  `REDUCTION` on the enclosing loop: a REDUCTION's private copy is only
  visible in the lexical extent of the construct, not in called routines
  or through pointers set up beforehand.
- Use `REDUCTION` only for variables updated directly in the loop body.
- Verify with the OpenMP CI test (1 vs N threads), not just a successful
  build.

## 7. Debugging tips

- Rebuild the right flavour (§4), run with `source SETUP/debug` (or
  `b2run -d <debugger>`), and check that the executable used is the one you
  rebuilt.
- MA28 sparse-solver crashes (array bounds inside `ma28*copy`/`ma30*copy`)
  usually mean an invalid matrix index from stencil assembly, not lack of
  workspace (MA28 reports workspace problems gracefully with `IFLAG<0`).
  In the structured code, set `ma28_for_9d_nwrite` (or
  `storage_9_kwrite_fmt`) in `b2mn.dat` to dump the matrix; decode row/column
  `i` to a cell via `i = (ix+2) + (iy+1)*(nx+2)`. A column beyond
  `(nx+2)*(ny+2)` points at a neighbour sentinel (`-2` for left/bottom,
  `nx+1`/`ny+1` for right/top) used as a real index.
- Structured-grid topologies with excluded regions, limiters or
  stellarator-island tangencies exercise rarely used neighbour logic; check
  reciprocity of `leftix/rightix/bottomix/topix` before trusting a
  stencil write into a neighbour's slot.
- `region(ix,iy,k)` holds the region number of each cell for the volume
  (`k=0`), x-directed (`k=1`) and y-directed (`k=2`) regions, set in
  `b2agfs.F`. A volume region of `0` marks an unused, dead or isolated
  cell, which has no equation solved (identity row in the matrix). The
  other numbers depend on the grid topology (1-D/linear, limiter, SN, DN,
  stellarator island, snowflake...). Look them up in the "Region
  definitions" chapter of the manual (`doc/solps/solps.tex`,
  `\label{cha:regions}`) rather than assuming, e.g., that `1` is the core
  and `2` the SOL. The number of volume regions is also expected in the
  `NREG` environment variable or an `NREG` file in the run directory,
  which the analysis scripts use.
- Eirene problems: look at `fort.44`/`fort.46` consistency, the Eirene
  printout in `run.log`, and Eirene's own CI in its repository for
  standalone changes.
