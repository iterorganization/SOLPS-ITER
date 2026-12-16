# askthedocs: answers in seconds, with citations

A knowledge layer over the SOLPS-ITER documentation corpus. Manuals, tutorials, the changelog, and every Fortran procedure are indexed into one searchable store. Every answer carries its citation, with a one-click deep link to the exact passage.

![The web version: a committed search, ranked hits, the citation pane open](assets/search-with-citations.png)

One install, three faces: a web app, a CLI, and MCP tools. One engine and one ranking behind all three. An answer looks the same on every face.

## Quick start

Python >= 3.10. The prerequisite is the repository this folder lives in: a SOLPS-ITER clone with its submodules initialized (`adas` excepted; it is pinned non-public). The optional documentation repositories (SOLPS-GUI, SOLPS-Tutorials) join the index when cloned beside it. From the clone root:

```sh
python3 -m venv .venv
.venv/bin/pip install 'tools/askthedocs[web,mcp]'
.venv/bin/askthedocs setup            # builds the index
```

The line above runs from the clone root. From inside `tools/` the same install reads `pip install './askthedocs[web,mcp]'`. The packages are not on PyPI, so pip always needs the folder path; the bare name cannot resolve. (On Windows and some shells the quotes can be double quotes; they keep the square brackets from being read by the shell.)

**Lighter installs.** The command above installs everything: the index, the terminal, the web service, and the agent face. The base install carries the index and the terminal alone (`pip install tools/askthedocs`); add `[web]` for the service, `[mcp]` for the agent face, or both for the full set. A face that is not installed refuses with the exact line to run. On a read-only shared checkout or an offline node, install from a wheelhouse of built wheels. Make it once on a machine with internet, from a writable checkout at the clone root (both `pip wheel` and plain `pip install tools/askthedocs` write `build/` and `*.egg-info/` into the source folder), for each Python it serves: `pip wheel --no-deps -w <dir> tools/askthedocs tools/solps-reader`, then `pip download -d <dir> 'tools/askthedocs[web,mcp]' 'tools/solps-reader[mcp]' 'setuptools>=77'`. On the node, `pip install --no-index --find-links <dir> 'askthedocs[web,mcp]'` builds nothing: it needs no setuptools in the venv (a venv of Python 3.12 or newer has none) and writes nothing in the checkout. Building from the folder instead (`pip install --no-build-isolation --no-index --find-links <dir> tools/askthedocs`) needs `setuptools>=77` in the venv (`pip install --no-index --find-links <dir> 'setuptools>=77'` first) and a writable copy of the package folder.

The virtual environment is the isolation guarantee. Everything this package needs installs inside `.venv`, so nothing it installs can affect any other Python on the machine, and no package held by any other Python can affect it. The one case a private environment cannot cover is a property of the interpreter itself, not of its packages: the SQLite FTS5 extension, named under If it refuses with its remedies.

The clone-root environment is the current story and it is provisional: which Python environment the SOLPS-ITER tools live in belongs to the ITER project and has to align with IMAS-Python. Until that decision lands, this tool ships with its own isolated environment as described above.

`setup` checks the checkout, then builds the index into `~/.local/share/askthedocs/`. That location is outside every checkout. Every face finds it from any directory; no configuration is necessary. Re-runs report freshness and never rebuild silently. `setup --force` rebuilds on demand; `setup --icon` additionally installs the desktop icon (an option, never a step: see The desktop icon below).

**Moving the index off your home directory.** The index (the database, its build manifest, and the companion files) lives in `~/.local/share/askthedocs/` by default. Home filesystems are often quota-limited, and an index over the full corpus is large: about 108 MB in the home (about 216 MB in the home during a rebuild, which stages a second copy beside the live index before swapping), as much again in the temporary folder during the build, and minutes by the machine and its load. The first full index build peaks near 1 GB of memory (about 997 MB to 1,048 MB during PDF extraction). One redirect moves all of it, wholesale: pass `--home /scratch/wherever` to `askthedocs setup`, `search`, `show`, or `status`, or export `ASKTHEDOCS_HOME=/scratch/wherever` in your shell. A build into a moved home records the location, so every face (the service included, started from any shell without the variable) finds the moved index from then on; the variable stays the override and wins over the record. An existing index moves without rebuilding: `mv ~/.local/share/askthedocs /scratch/` then `export ASKTHEDOCS_HOME=/scratch/askthedocs` (or record the new location once: `mkdir -p ~/.local/share/askthedocs && echo /scratch/askthedocs > ~/.local/share/askthedocs/index-home.txt`). The desktop icon, if you installed one, needs no refresh when the index moves: it carries no location and reads the record, as every face does. An assistant reached through MCP follows the recorded location too; set the variable in the environment that starts the MCP server only to override it (the manual says how, under "Ask an assistant").

**The desktop icon.** It is optional. `setup --icon` installs it with a build; `askthedocs shortcut` installs it any time without one. It opens the web version: the full certified app, one gesture, no terminal. The icon keeps the path of the `askthedocs` command of the install it was made from. If that install is moved or deleted, a click says so and names the fix: run `askthedocs shortcut` again, in a terminal, from the install you want. There is one icon per user: a second install's command replaces the first icon and says which install the old one started. It lands in your platform's launcher, all user-level, no administrator needed:

| OS | The icon lands |
|---|---|
| macOS | a generated `.app` under `~/Applications` |
| Linux | a `.desktop` entry in `~/.local/share/applications` |
| Windows | a `.cmd` in the per-user Start Menu |

`askthedocs shortcut --remove` takes it back out and says which install the icon started.

**Windows.** Every command in this README applies with the venv's Scripts directory in place of bin: `.venv\Scripts\askthedocs` wherever you read `.venv/bin/askthedocs` (`py -3 -m venv .venv` creates the venv). That one translation rule covers them all.

### If it refuses

Every refusal is loud and names its own fix. The four you might meet on day one:

- **The checkout is missing or half-initialized:** `setup` refuses and lists the submodule states with the missing ones named.
- **No index yet:** every read face (search, web, MCP) refuses and points at `askthedocs setup`.
- **The index home points somewhere empty:** the refusal names the index it is not reading and the two ways back (drop the redirect, or move the index).
- **No FTS5 in your Python:** named as such, with the fix. The index needs an SQLite with the FTS5 extension; it is a compile-time option of SQLite, not a pip package. On Linux x86_64 the fallback wheel installs automatically with this package, on Python 3.14 and older (no administrator anywhere). Elsewhere, and on Python 3.15 and newer, the remedy is a Python built with FTS5 (standard python.org installers and mainstream distributions ship it); the pysqlite3-binary wheel is built for Linux x86_64 only, for Python 3.8 to 3.14.

## Updates

The install copies the code. After `git pull`, re-run the install line above and the tools run the new code; the index itself stays valid (a rebuild is keyed to the corpus, not the code). The never-stale alternative is an editable install: `pip install -e 'tools/askthedocs[web,mcp]'` from the clone root makes `git pull` the update itself, no pip command needed.

To keep the gap visible, every index build (a fresh build, a freshness re-run, the web-triggered rebuild) compares the checkout against the commit it last built from and prints one notice line, with the exact re-run command, when the checkout moved since the last build. It prints once per new commit and stays quiet after, also after a re-install. `askthedocs --version` names the commit of the last build beside the version number.

## Three ways in

**Web.** Run `.venv/bin/askthedocs open` (or click the icon, if you installed one). The service listens on `127.0.0.1`, on port 18400 or the next free one, and serves the certified client from the install. `askthedocs stop` stops it. It also stops by itself after four hours without use. `open --port N` starts it on another port, and `open --restart` stops the running service and starts a fresh one.

**Opening over SSH / remote hosts.** Over SSH (`SSH_CONNECTION` or `SSH_TTY` set), `askthedocs open` skips launching a browser by default and prints the local URL plus the `ssh -N -L` port-forward command (`--no-browser` does the same locally). To open a browser directly on the remote host (X11/VNC), set `BROWSER` if no default HTML handler is registered and pass `--browser`:

```sh
env BROWSER=firefox .venv/bin/askthedocs open --browser
```

Or set `BROWSER` once for your session (`export BROWSER=firefox` in `bash`/`sh`, `setenv BROWSER firefox` in `tcsh`/`csh`) and run `.venv/bin/askthedocs open --browser`.

![The workbench at rest: the search box, example queries, the day's specimen](assets/landing-rest.png)

**Terminal.** Ranked hits with citations, passages by id, freshness on demand:

```sh
.venv/bin/askthedocs search "limiter configurations"   # ranked hits, phrase-tier marked
.venv/bin/askthedocs search b2mndr_stim                # exact switch name ranks first
.venv/bin/askthedocs show <chunk_id>                   # full passage + provenance
.venv/bin/askthedocs status                            # corpus drifted since the build?
```

**Assistants.** askthedocs speaks MCP: two tools, `search_docs` (corpus search with citations) and `get_chunk` (the full passage behind a hit). The standard wiring needs no environment. One-line registration, user scope, stdio:

```sh
<your-client> mcp add --scope user askthedocs \
  -- /full/path/to/venv/bin/askthedocs-mcp
```

The full wiring recipes, for every client kind, are in the manual.

## What it can do

**Search that understands the corpus.**

- Every hit carries its citation: source, section, page.
- While you type, you see results for exactly what is typed, plus real corpus-word suggestions.
- Zero hits? The index offers words that extend yours, each with its true result count.
- Singular and plural match each other automatically.
- Documents with your words as an adjacent phrase rank first.
- A query naming a switch or procedure ranks its own entry first.
- Quoted phrases for exact work. Raw FTS5 syntax for power users. Invalid syntax falls back to plain terms.
- Filter any result set by cluster: manuals, tutorials, Fortran, switches, and more.

**Reading and citing.**

- The passage pane shows the full text with its provenance.
- One click copies the citation, a restoring deep link, or the chunk id.
- The chunk id is a deep link. Fetch any passage by id alone, from any face.

**The corpus, kept honest.**

- `status` re-hashes the corpus and reports current or drifted, per repository.
- The corpus modal shows every repository at its pinned commit.
- Rebuild from the web: evidence-carrying confirmations, live progress, search answering throughout.

Every point above is documented task by task, with screenshots, in the manual.

## The manual

The deep guide is **askthedocs-Manual.md**, beside this file. A screenshot at every step.

## License

Maintained by Alfonso Sacco.

EUPL-1.1, Copyright 2026 Alfonso Sacco; see `LICENSE.md`. The web client bundles OFL-licensed fonts and MIT-licensed Svelte runtime code; their notices travel in `web/THIRD-PARTY-NOTICES.md` and, inside a built wheel, in its licenses folder.
