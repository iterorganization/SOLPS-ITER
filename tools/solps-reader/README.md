# SOLPS-Reader: read the five families, catalog your runs

SOLPS-Reader reads five families of SOLPS-ITER output files, natively from the bytes, at any path. Your own runs read the same way, verified value by value against real ITER data. The run catalog is the second tool in this package: a machine-verifiable record over the public example runs and your own, rendered as a static site. One install ships both.

The reader speaks through two doors: a CLI and MCP tools. The same readers sit behind both. The run catalog is its own thing: not a view of the readers, but a record built from runs. You can also use it for your own runs and it builds the same pages; the recipe is in the manual.

## Quick start

Python >= 3.10. The prerequisite is the repository this folder lives in: a SOLPS-ITER clone with its submodules initialized (`adas` excepted; it is pinned non-public). From the clone root:

```sh
python3 -m venv .venv
.venv/bin/pip install tools/solps-reader
.venv/bin/solps-reader setup            # verifies the checkout, 5 seconds
```

`setup` verifies the checkout and prints where it found it. A missing or half-initialized checkout is refused loudly, the remedy named in the message.

**The agent face is an extra.** The install above carries the readers, the command line, and the catalog. The agent face needs the MCP stack: `.venv/bin/pip install 'tools/solps-reader[mcp]'` from the clone root, or `pip install './solps-reader[mcp]'` from inside `tools/`. Without it, everything else works unchanged and the agent command refuses with that same line. On a read-only shared checkout or an offline node, install from a wheelhouse of built wheels. Make it once on a machine with internet, from a writable checkout at the clone root (both `pip wheel` and plain `pip install tools/solps-reader` write `build/` and `*.egg-info/` into the source folder), for each Python it serves: `pip wheel --no-deps -w <dir> tools/askthedocs tools/solps-reader`, then `pip download -d <dir> 'tools/askthedocs[web,mcp]' 'tools/solps-reader[mcp]' 'setuptools>=77'`. On the node, `pip install --no-index --find-links <dir> 'solps-reader[mcp]'` builds nothing: it needs no setuptools in the venv (a venv of Python 3.12 or newer has none) and writes nothing in the checkout. Building from the folder instead (`pip install --no-build-isolation --no-index --find-links <dir> tools/solps-reader`) needs `setuptools>=77` in the venv (`pip install --no-index --find-links <dir> 'setuptools>=77'` first) and a writable copy of the package folder.

The virtual environment is the isolation guarantee. Everything this package needs installs inside `.venv`, so nothing it installs can affect any other Python on the machine, and no package held by any other Python can affect it.

The clone-root environment is the current story and it is provisional: which Python environment the SOLPS-ITER tools live in belongs to the ITER project and has to align with IMAS-Python. Until that decision lands, this tool ships with its own isolated environment as described above.

**Windows.** Every command in this README applies with the venv's Scripts directory in place of bin: `.venv\Scripts\solps-reader` wherever you read `.venv/bin/solps-reader` (`py -3 -m venv .venv` creates the venv). That one translation rule covers them all.

### If it refuses

Every refusal is loud and names its own fix. The three you might meet on day one:

- **The checkout is missing or half-initialized:** `setup` and every analysis command refuse, the missing submodules named in the message.
- **A grid or species mismatch in a state diff:** refused with exit 2, one clean line, never a traceback.
- **An MCP call without its path:** answered by a loud named error carrying an example call, so the wrong invocation explains itself.

## Updates

The install copies the code. After `git pull`, re-run the install line above (the bare spelling, or the `[mcp]` spelling if you use the agent face) and the tools run the new code; built catalogs stay readable. The never-stale alternative is an editable install: `pip install -e tools/solps-reader` from the clone root makes `git pull` the update itself, no pip command needed.

Every catalog build compares the checkout against the commit it last built from and prints one notice line, with the exact re-run command, when the checkout moved since the last build (once per new commit, quiet after, also after a re-install). `solps-reader --version` names the commit of the last build beside the version number.

## Ways into the reader

**Terminal.** Each family summarizes in one command, shown here on the public ITER_2275 example run:

```sh
R=/path/to/unpacked/ITER_2275_Donly_20MW

.venv/bin/solps-reader ft44 summary $R/run_restart/fort.44
.venv/bin/solps-reader state summary $R/run_restart/b2fstate \
    --check-grid $R/baserun/b2fgmtry
.venv/bin/solps-reader plasma summary $R/run_restart/b2fplasma
```

Errors are one clean line, never a traceback. Exit 2 means an unreadable file or a usage error. The same run's files also plot and compare, one command per picture:

```sh
.venv/bin/solps-reader ft44 plot $R/run_restart/fort.44 --field tab2 \
    --geometry $R/baserun/b2fgmtry -o field-map.png
.venv/bin/solps-reader state diff $R/baserun/b2fstati $R/run_restart/b2fstate \
    --geometry $R/baserun/b2fgmtry --b2time-b $R/run_restart/b2time.nc -o deck
```

The first command wrote the map below. The second wrote the deck, whose te figure follows.

![The divertor field map: ft44 plot of fort.44 field tab2, R-Z geometry from the sibling b2fgmtry](assets/field-map.png)

![The state diff deck's te figure: electron temperature A | B | B-A over the restart pair, shared scale and diverging diff in real R-Z geometry](assets/state-diff.png)

**Assistants.** SOLPS-Reader speaks MCP: fourteen read-only tools for run analysis. Run inventories, field detail, convergence verdicts, plasma digests, changelog search, catalog summaries. The face rides the `[mcp]` extra (see Quick start). The standard wiring needs no environment. One-line registration, user scope, stdio:

```sh
<your-client> mcp add --scope user solps-reader \
  -- /full/path/to/venv/bin/solps-mcp
```

Every tool takes its path explicitly; the server never assumes a location. The full tool inventory and the per-call rules are in the manual.

## The run catalog

The second tool, answering a different question: not "what is in this file" but "what ran, and what did it set". For each cataloged run it records which exact code commit produced it, whether it actually converged, its wall and target power loads, and every switch its effective input deck sets.

![The landing's Switches section: every documented switch joined to the runs that set it](assets/landing-switches.png)

The package ships no pre-built catalog: a catalog is a build product and yours is one command away. Zero setup first: the bundled gallery builds synthetic runs through the real path and prints where the site is. Where the tools find the public example runs (in `--home` or `$SOLPS_READER_HOME/runs/examples`, the per-user share, or a checkout they can find), the gallery catalogs those too, as one more group, and that takes minutes (2 minutes 51 seconds on one machine, with nine example runs). Your own runs build the same pages, from as many folders as you work with:

```sh
.venv/bin/solps-reader catalog gallery   # zero setup, synthetic runs
.venv/bin/solps-reader catalog add /path/to/runs
.venv/bin/solps-reader catalog build
.venv/bin/solps-reader catalog open
```

**Opening over SSH / remote hosts.** Over SSH (`SSH_CONNECTION` or `SSH_TTY` set), `catalog open` skips launching a browser by default and prints the built `index.html` path plus local-viewing steps (`--no-browser` skips locally too). To open a browser directly on the remote host (X11/VNC), set `BROWSER` if no default HTML handler is registered and pass `--browser`:

```sh
env BROWSER=firefox .venv/bin/solps-reader catalog open --browser
```

Or set `BROWSER` once for your session (`export BROWSER=firefox` in `bash`/`sh`, `setenv BROWSER firefox` in `tcsh`/`csh`) and run `.venv/bin/solps-reader catalog open --browser`.

The public example runs (the Zenodo releases) join the same way: put them under `<home>/runs/examples` when redirected with `--home` or `$SOLPS_READER_HOME`, under `~/.local/share/solps_reader/runs/examples`, or use a SOLPS-ITER checkout whose `runs/examples` folder holds them. The rules are in the manual, under "The catalog in depth". They appear as the fixed last group.

Every value on every page renders from a JSON manifest with an MD5 inventory of its inputs. The catalog check proves that a rebuild of the example runs gives the same files every time.

**Moving the catalog off your home directory.** The remembered sources, the analysis cache, and every built site live in your per-user share by default. Home filesystems are often quota-limited, and a catalog over hundreds of runs is large. One redirect moves all of it, wholesale: pass `--home /scratch/wherever` to any catalog verb, or export `SOLPS_READER_HOME=/scratch/wherever` once in your shell and every verb (including `catalog open`) follows it.

![A run dossier: provenance, verdict sparklines, wall loads, the switch table](assets/run-dossier.png)

**The maintainer contract.** Nothing ships: the catalog is a build product. A new release of the example runs asks for nothing: the example runs are optional for a user, and the committed list stays at the release its record names. Take a newer release only when you want it, and change the release and the list together: run the one build command with `--in-tree`, cut the committed expected manifest again with `solps-reader catalog recut` (the list of a build made twice), update the structural run and family counts pinned in `catalog/check_catalog.sh`, bump the version, and push. A B2.5 release that changes only the documented switches requires nothing: every catalog build rebuilds the switch inventory from your checkout (so changed switches flow in automatically, nothing updated by hand), and the catalog check builds at the B2.5 its list records.

**When B2.5 moves.** The expected manifest records the B2.5 commit, the example release and the matplotlib it was cut from. Every catalog build makes the switch inventory from the `modules/B2.5` of your checkout, so your switch tables and your switch index page always follow the code you have. When that B2.5 differs from the one the expected manifest records, `solps-reader catalog build` says so before it builds: how far ahead or behind your B2.5 stands, which files changed, and what the reader reads in each. `check_catalog.sh` builds the examples at the B2.5 the expected manifest records, in temporary folders, whatever your checkout holds, so a move of B2.5 does not fail the check while that commit can be had (offline, or after the remote rewrote its history away, the check stops and says which). To move the reference to a newer B2.5, cut the list again: `solps-reader catalog recut` builds the examples from nothing twice with the check's own builders, requires the two lists to be the same bytes, writes the expected manifest of your matplotlib with its record, and prints what changed against the old list (`--dry` shows the verdict and leaves the committed list alone). Then commit the list it names. A picture's pixels depend on the matplotlib version, so one committed list stands per version (`catalog/expected-manifest.json`, and `catalog/expected-manifest-matplotlib-<version>.json` beside it): the check takes the list whose record names the matplotlib it runs with, and says so plainly when none stands for yours; to add one, run the command under that matplotlib and commit the new file beside the first.

## What it can do

**Five families, read natively.** One reader per family, each format taken from the code's own writers:

| Files | What they hold | Module |
|-------|----------------|--------|
| `fort.44`, `fort.46` | EIRENE source terms and wall tallies (ASCII) | `solps_reader.ft44`, `solps_reader.ft46` |
| `b2*.nc` | solver histories (NetCDF-3) | `solps_reader.nc` |
| `b2fstate`, `b2fgmtry` | plasma state, geometry (cf-ASCII) | `solps_reader.state`, `solps_reader.gmtry` |
| `b2fplasma`, `b2fplasmf` | the full solution (binary or ASCII twin) | `solps_reader.plasma` |

- The package is read-only, forever: it never writes or modifies SOLPS output files.
- It needs only numpy, matplotlib, Pillow and scipy: no netCDF4, no MATLAB.
- Not bound to the examples: parsing goes by format and version, never by known file. Use it on your own runs: point any command at any path. The example layout matters only to the catalog verbs.
- The catalog check proves that a rebuild of the example runs gives the same files, every file hashed.

Every other file kind a run folder can carry is accounted for, each with its fate, in `catalog/COVERAGE.md`.

**Read, export, plot, compare.**

- fort.44 and fort.46: a per-field statistics table, one field exported to NumPy or CSV, fort.44 fields plotted on the index grid or in real R-Z geometry.
- NetCDF histories: dimensions and per-variable tables, one variable dumped, the solver's convergence traces plotted.
- b2fstate: the full summary with an optional cross-check against the geometry file (interior and guard-cell conventions handled, never mixed), two same-grid states diffed into an A/B deck, a grid or species mismatch refused, never guessed.
- b2fplasma and its ASCII twin, detected from the bytes: the summary with the quasineutrality check, any single record inspected, every record exported at once, every version from unstamped `00.000.000` through `03.000.010`.
- Any run directory, over MCP: which files exist and the run's identity (grid, species, code version), read from the headers.

**The run catalog.**

- For each cataloged run, yours or a public example: which exact code commit produced it, whether it converged, and its wall and target power loads.
- Every switch its effective input deck sets, joined against the documented defaults.
- Your own runs catalog the same way, from as many folders as you work with; `catalog compare` decks any two runs against each other.
- Every page renders from an MD5-inventoried manifest; the catalog check proves the site rebuilds exactly: every file by its bytes, each picture by its pixels.

Every point above is documented task by task, with screenshots, in the manual.

## The manual

The deep guide is **solps-reader-Manual.md**, beside this file. Every file family in byte-level detail, the full CLI table, the catalog in depth.

## License

Maintained by Alfonso Sacco.

EUPL-1.1, Copyright 2026 Alfonso Sacco; see `LICENSE.md`. The catalog site bundles OFL-licensed fonts; their notices travel in `catalog/fonts/`.
