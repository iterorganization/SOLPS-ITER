# SOLPS-ITER tooling: run analysis and documentation search

This folder delivers two self-contained packages from the SOLPS-ITER tooling effort, maintained by Alfonso Sacco. Each folder carries a short landing README plus an illustrated manual; this page is the orientation.

## What is here

| Folder | What it is |
|--------|------------|
| `solps-reader/` | **Run analysis.** Reads the five families of SOLPS-ITER output files (`fort.44`, `fort.46`, NetCDF-3 `b2*.nc`, `b2fstate`/`b2fgmtry`, and the full-solution `b2fplasma`/`b2fplasmf`) with a CLI and a Python API, verified byte-level against real ITER data. Includes a fourteen-tool MCP server for AI-assisted analysis, and the **run catalog**: a static, browsable site you build over your own runs (a zero-setup gallery demonstrates it), recording for each run which code commit produced it, whether it converged, its wall and target power loads, and the switches its effective input deck sets. It catalogs runs from as many folders as you work with (`catalog add` each once; new groups sit last and `catalog move` repositions them, display order never auto-sorts; then build; `catalog compare` decks any two runs against each other, across folders included). A short README lands the quick start; `solps-reader-Manual.md` is the deep reference. |
| `askthedocs/` | **Documentation search.** One ranked search over the SOLPS-ITER manuals, the dated changelog, the tutorials, the full `b2mn.dat` switch inventory, and the B2.5 + EIRENE Fortran source indexed by procedure. Two optional documentation repositories, SOLPS-GUI (which joins through its documentation) and SOLPS-Tutorials (the tutorials above), are indexed when cloned beside the SOLPS-ITER checkout; absent, they are named at build time and add nothing. Every answer carries its citation, with a one-click deep link from any hit to the exact passage. Serves a local web app, a CLI, and MCP tools from one install. Its docs are split the same way: a short README plus `askthedocs-Manual.md`. |

Both packages are plain source; the search index and the run catalog are built locally, once, on the machine that uses them (no site, no database, no tarball ships). Built pieces ship in both packages. The askthedocs web client is the page the web version serves. The catalog's expected manifests are the lists of file hashes the solps-reader catalog check compares a rebuild against, one list for each matplotlib version the check knows.

## Quick start

The prerequisite is the repository this folder lives in: a clone of SOLPS-ITER with its submodules initialized (`adas` excepted; it is pinned non-public). Both packages install the same way (Python >= 3.10, a virtual environment, one `pip install` each), from the clone root:

```sh
python3 -m venv .venv

# run analysis + the run catalog site
.venv/bin/pip install tools/solps-reader
.venv/bin/solps-reader setup          # verifies the SOLPS-ITER checkout, 5 seconds

# the catalog is a build product (nothing ships pre-built). Zero-setup
# look, synthetic runs through the real path (setup recorded the catalog
# builders, so catalog verbs run from any directory; pass --catalog or
# set $SOLPS_READER_CATALOG to override):
.venv/bin/solps-reader catalog gallery

# the same site over your own runs: as many folders as you work
# with (an archive folder and a current folder, or more; display
# order = the order you add them, example runs always last):
.venv/bin/solps-reader catalog add /path/to/archive
.venv/bin/solps-reader catalog add /path/to/current
.venv/bin/solps-reader catalog move current 1   # display order is yours
.venv/bin/solps-reader catalog build
.venv/bin/solps-reader catalog open       # your built site
.venv/bin/solps-reader catalog compare group-a/FAM/run group-b/FAM/run

# documentation search (the index builds from the same clone, once)
.venv/bin/pip install 'tools/askthedocs[web,mcp]'
.venv/bin/askthedocs setup            # builds the index
.venv/bin/askthedocs open             # the web version
```

The commands above run from the clone root. From inside `tools/` the same installs read `pip install ./solps-reader` and `pip install './askthedocs[web,mcp]'`. The packages are not on PyPI, so pip always needs the folder path; the bare name cannot resolve. The `solps-reader` line above installs the readers, the CLI, and the catalog; add `[mcp]` for the agent face. Lighter installs exist for `askthedocs` (terminal-only, or adding `[web]` or `[mcp]` alone). Each package's README lists these options under Quick start.

The virtual environment is the isolation guarantee. Everything the two packages need installs inside `.venv`, so nothing they install can affect any other Python on the machine, and no package held by any other Python can affect them. The one case a private environment cannot cover is a property of the interpreter itself, not of its packages: the SQLite FTS5 case is named in the askthedocs README with its remedies. Installing Python applications into a private environment of their own is the standard practice across the Python ecosystem; this delivery applies that principle from day one.

The clone-root environment is the current story and it is provisional: which Python environment the SOLPS-ITER tools live in belongs to the ITER project and has to align with IMAS-Python. Until that decision lands, each tool ships with its own isolated environment as described above.

The catalog site needs no server and no network: it is static HTML that works offline. The askthedocs web app starts with a single command, `askthedocs open`. Its desktop icon is an option: `askthedocs setup --icon` installs it. Both packages also run as MCP servers for AI-assisted workflows, with the wiring recipes in their READMEs.

## Opening over SSH

Over SSH (`SSH_CONNECTION` or `SSH_TTY` set), both `solps-reader catalog open` and `askthedocs open` skip launching a browser by default and print the steps for viewing locally.

- **Open a browser on the remote machine (X11/VNC):** pass `--browser`, and set `BROWSER` if the host has no default HTML handler registered (`env` works in both `tcsh`/`csh` and `bash`):

```sh
env BROWSER=firefox .venv/bin/solps-reader catalog open --browser
env BROWSER=firefox .venv/bin/askthedocs open --browser
```

  You can also set `BROWSER` once for the session (`export BROWSER=firefox` in `bash`/`sh`, or `setenv BROWSER firefox` in `tcsh`/`csh`) and then run the `open --browser` commands directly.

- **Open in a browser on your local machine (SSH port-forwarding):** run plain `askthedocs open` (or serve the built catalog directory with `python3 -m http.server`) and follow the printed `ssh -N -L ...` port-forward command in a local terminal. Pass `--no-browser` to print the address without launching a browser locally as well.

## License

Both packages ship under the EUPL-1.1, Copyright 2026 Alfonso Sacco. Font and runtime notices travel inside the folders they apply to.
