"""The case gallery: the bundled fixtures through the real build
path, every display case on one page — pinned so the gallery cannot
silently stop showing a case.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

from solps_reader import floor
from solps_reader import cli

CATALOG = Path(__file__).resolve().parents[1] / "catalog"
sys.path.insert(0, str(CATALOG))


def _catalog_copy(tmp: Path) -> Path:
    dst = tmp / "pkg" / "catalog"
    shutil.copytree(
        CATALOG, dst,
        ignore=shutil.ignore_patterns("out", "__pycache__", "*.pyc"))
    # the gallery's fixtures ship in tests/fixtures — the copied tree
    # needs them beside it (the checkout shape)
    shutil.copytree(CATALOG.parent / "tests" / "fixtures",
                    dst.parent / "tests" / "fixtures")
    return dst


def test_catalog_gallery_builds_every_case(
        checkout_factory, tmp_path: Path, monkeypatch, capfd) -> None:
    monkeypatch.setenv(floor.REPOS_ENV, str(checkout_factory()))
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "nohome")
    monkeypatch.chdir(tmp_path)
    cat = _catalog_copy(tmp_path)

    rc = cli.main(["catalog", "gallery", "--catalog", str(cat)])
    res = capfd.readouterr()
    assert rc == 0, res.err + res.out
    assert "gallery site:" in res.out
    assert "catalog open" not in res.out

    out_tree = (tmp_path / "nohome" / ".local" / "share" / "solps_reader"
            / "catalog" / "gallery" / "out")
    site = (out_tree / "site" / "index.html").read_text(encoding="utf-8")
    # the collision: the same family name in two groups, distinct
    # pages; the examples group is ABSENT in this env (no corpus), so
    # it stays named on the not-cataloged line instead
    assert site.index('grp-h"><a href="alpha/index.html">alpha</a>') \
        < site.index('grp-h"><a href="beta/index.html">beta</a>')
    assert (out_tree / "site" / "alpha" / "FAM_X" / "run_a"
            / "index.html").is_file()
    assert (out_tree / "site" / "beta" / "FAM_X" / "run_c"
            / "index.html").is_file()
    # the sick folders: named on the landing, never a failed build
    assert "Not cataloged at last build</h3>" in site
    assert "sick-empty" in site and "sick-junk" in site
    assert "Example runs" in site
    # the automatic family pair (alpha/FAM_X) and the recorded
    # cross-group pair both decked and paged; the landing's light
    # deck index links the family deck and the rail carries its
    # A/B item under the family
    assert "Recorded pairs (catalog compare)" in site
    assert 'href="comparisons/alpha/FAM_X/index.html"' in site
    assert ">A/B comparison</a>" in site
    assert (out_tree / "site" / "comparisons" / "alpha" / "FAM_X"
            / "index.html").is_file()
    assert (out_tree / "site" / "compare"
            / "alpha__FAM_X__run_a__vs__beta__FAM_X__run_c"
            / "index.html").is_file()
    # each deck summary's first line names its two runs by their
    # catalog names, never by a path: the deck reads the same
    # wherever the tree stands
    for deck, first in (
            (out_tree / "figures" / "alpha__FAM_X__diff",
             "state diff: A alpha/FAM_X/run_a -> B alpha/FAM_X/run_b"),
            (out_tree / "figures" / "compare"
             / "alpha__FAM_X__run_a__vs__beta__FAM_X__run_c__diff",
             "state diff: A alpha/FAM_X/run_a -> B beta/FAM_X/run_c")):
        summary = (deck / "diff_summary.txt").read_text(encoding="utf-8")
        assert summary.splitlines()[0] == first
    # the gallery never touches the user's own sources or site
    user_catalog = (tmp_path / "nohome" / ".local" / "share" / "solps_reader"
                 / "catalog")
    assert not (user_catalog / "sources.json").exists()
    assert not (user_catalog / "out").exists()


def test_diff_figure_with_gmtry_emits_no_matplotlib_deprecation() -> None:
    import warnings
    import numpy as np
    from matplotlib import pyplot as plt
    from solps_reader.gmtry import B2fgmtry

    nx, ny = 2, 2
    gx, gy = nx + 2, ny + 2
    crx = np.zeros((gx, gy, 4), dtype=float)
    cry = np.zeros((gx, gy, 4), dtype=float)
    for ix in range(gx):
        for iy in range(gy):
            crx[ix, iy] = [ix, ix + 1, ix, ix + 1]
            cry[ix, iy] = [iy, iy, iy + 1, iy + 1]
    gmtry = B2fgmtry(
        version="03.000.010", git_hash=None, nx=nx, ny=ny,
        fields={"crx": crx, "cry": cry},
    )
    a = np.ones((nx, ny), dtype=float)
    b = np.full((nx, ny), 2.0, dtype=float)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        fig = cli._diff_figure(
            "te", "eV", a, b,
            title_a="a", title_b="b", gmtry=gmtry, nx=nx, ny=ny, annotation="",
        )
        plt.close(fig)
    depr = [
        w for w in caught
        if issubclass(w.category, (DeprecationWarning, PendingDeprecationWarning))
    ]
    assert not depr, [str(w.message) for w in depr]

