# Instructions for AI coding agents

This repository is SOLPS-ITER, a tokamak edge-plasma simulation suite
(B2.5 fluid plasma code coupled to the Eirene Monte Carlo neutral code).

Before working in this tree, or in any SOLPS-ITER run directory, read:

1. **`SKILL.md`** (in this directory): how to set up the environment,
   build, run and fetch example cases, and debug. It covers both the
   structured and the unstructured (wide/extended grids) code versions,
   and laptop, HPC and central installations.
2. **`CONTRIBUTING.md`**: the binding rules for any code change
   (branches, pull requests, documentation and converter updates required
   in the same commit, portability, coding style). Read it before
   modifying any source, script or Makefile. For Eirene, also
   `modules/Eirene/CONTRIBUTING.md` and `modules/Eirene/coding_rules.md`.
3. **`doc/solps/solps.tex`**: the user manual, for anything not covered
   above.

Essential rules (details in the files above):

- SOLPS-ITER runs in **tcsh**: `source setup.csh [<COMPILER>]` from the
  top of the installation before building or running anything.
- Never delete or overwrite run results (`b2fstate`, `b2fplasma`,
  `b2fstati`, `b2mn.prt`) unless the user explicitly asks for it.
- Never commit files from `*.local` locations (`src.local/`,
  `modules.local/`, `include.local/`, `SETUP/*.local`) or a locally
  modified `.gitmodules`. Changes inside submodules (`modules/B2.5`,
  `modules/Eirene`, ...) are committed in the submodule first.
- Do not commit or push unless the user asks you to.
- Keep any local implementation details (site, machine, compiler,
  library paths) in the `SETUP/*.$HOST_NAME.$COMPILER` files and the
  `modules/<module>/config/config.$HOST_NAME.$COMPILER` files, not
  elsewhere in the code.
