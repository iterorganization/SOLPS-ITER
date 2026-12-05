"""Catalog page escaping, relative link depths, sort regex, nested decks, and layout safety tests."""
from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path

import numpy as np
import pytest
from scipy.io import netcdf_file as NetCDFFile

CATALOG = Path(__file__).resolve().parents[1] / "catalog"


def _load_catalog_mod(name: str):
    if str(CATALOG) not in sys.path:
        sys.path.insert(0, str(CATALOG))
    spec = importlib.util.spec_from_file_location(
        f"{name}_e3_test", CATALOG / f"{name}.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _write_min_run(run_dir: Path) -> None:
    run_dir.mkdir(parents=True, exist_ok=True)
    with NetCDFFile(str(run_dir / "b2time.nc"), "w") as nf:
        nf.createDimension("time", None)
        t = nf.createVariable("timesa", "d", ("time",))
        t[:] = np.linspace(0.0, 1.0, 8)
        m = nf.createVariable("tmne", "d", ("time",))
        m[:] = np.full(8, 1.0)


def test_catalog_stamp_escapes_code_git_and_crumbs_do_not_double_escape() -> None:
    bc = _load_catalog_mod("build_catalog")
    stamp = bc.catalog_stamp([{"run_family": "g/f", "code_git": "<svg/onload=1>"}])
    assert "<svg" not in stamp
    assert "&lt;svg/onload=" in stamp

    pg = bc.build_group_page("g", "A & B", [], {})
    assert "A &amp; B" in pg
    assert "&amp;amp;" not in pg

    fam_pg = bc.build_family_page(
        "g", "A & B", "F & 1",
        [{"name": "g/F & 1/run1", "machine": "ITER", "verdict": "plateaued",
          "grid": None, "species": None, "code_git": None,
          "has_wall_loads": False}],
        None, None, None, None,
    )
    assert "&amp;amp;" not in fam_pg

    run_pg = bc.build_run_page(
        {"name": "g/F & 1/run1", "machine": "ITER", "run_family": "g/F & 1",
         "group": "g", "group_label": "A & B", "verdict": "plateaued",
         "manifest": "manifests/runs/x.json"},
        {"files": {}, "wall_geometry": {}},
    )
    assert "&amp;amp;" not in run_pg


def test_dynamic_relative_depths_for_nested_shallow_and_dual_pages() -> None:
    bc = _load_catalog_mod("build_catalog")

    # Depth 4: g/fam/sub/run1 -> root is ../../../../
    r_deep = {
        "name": "g/fam/sub/run1", "machine": "ITER", "run_family": "g/fam",
        "group": "g", "group_label": "g", "verdict": "plateaued",
        "manifest": "manifests/runs/g__fam__sub__run1.json",
    }
    html_deep = bc.build_run_page(
        r_deep, {"files": {}, "wall_geometry": {}},
        comparison={"run_family": "g/fam"},
        recorded_pairs=[{"a": "g/fam/sub/run1", "b": "g/fam/sub/run2",
                         "deck": "figures/compare/pair__diff"}],
    )
    assert 'href="../../../../index.html"' in html_deep
    assert 'href="../../../../switches/index.html"' in html_deep
    assert 'href="../../../../comparisons/g/fam/index.html"' in html_deep
    assert 'href="../../../../compare/pair/index.html"' in html_deep
    assert 'href="../../../index.html">group page</a>' in html_deep

    # Depth 2: g/run1 -> root is ../../
    r_shallow = {
        "name": "g/run1", "machine": "ITER", "run_family": "g/run1",
        "group": "g", "group_label": "g", "verdict": "plateaued",
        "manifest": "manifests/runs/g__run1.json",
    }
    html_shallow = bc.build_run_page(r_shallow, {"files": {}, "wall_geometry": {}})
    assert 'href="../../index.html"' in html_shallow
    assert 'href="../../switches/index.html"' in html_shallow
    assert 'href="../index.html">group page</a>' in html_shallow

    # Dual folder-as-run on family page (depth 2)
    sr_html = bc.self_run_section({
        "r": {"name": "g/fam"}, "m": {"files": {}},
        "ss": None, "ss_absent": None, "fam_deck": None, "pairs": [],
    })
    assert '<a href="../index.html">group page</a>' in sr_html
    assert 'href="../../switches/index.html"' in sr_html
    assert "../../../switches/index.html" not in sr_html


def test_sort_script_accepts_positive_scientific_notation() -> None:
    bc = _load_catalog_mod("build_catalog")
    assert "(?:e[+-]?\\d+)?" in bc.SCRIPT
    assert "(?:e-?\\d+)?" not in bc.SCRIPT
    matches = re.findall(r"e\[(\+-|-\+)\]\?\\d\+", bc.SCRIPT)
    assert len(matches) == 2


def test_switchsets_resolves_nested_family_base_deck(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bs = _load_catalog_mod("build_switchsets")
    root = tmp_path / "runs"
    nested_run = root / "ITER_demo" / "sub" / "run1"
    _write_min_run(nested_run)
    (nested_run / "b2mn.dat").write_text(
        "*endphy\n'b2mndr_ntim' '10'\n", encoding="ascii"
    )
    base_dir = root / "ITER_demo" / "baserun"
    base_dir.mkdir(parents=True)
    (base_dir / "b2mn.dat").write_text(
        "*endphy\n'b2mndr_ntim' '5'\n", encoding="ascii"
    )
    inv_path = tmp_path / "inv.json"
    inv_path.write_text(
        json.dumps({
            "schema": "1",
            "counts": {"switches": 1},
            "sources": {},
            "switches": [
                {"switch": "b2mndr_ntim", "default": "1", "documented": True}
            ],
        }),
        encoding="utf-8",
    )
    groups = [{"slug": "runs", "label": "runs", "path": root, "status": "ok"}]
    ss = bs.build(groups, inventory_path=inv_path)
    assert "runs/ITER_demo" in ss["family_decks"]
    assert ss["family_decks"]["runs/ITER_demo"]["switches"]["b2mndr_ntim"] == "5"


def test_single_run_root_refused_and_deck_manifest_cannot_collide_with_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bm = _load_catalog_mod("build_manifests")

    single = tmp_path / "one_run"
    _write_min_run(single)
    out_single = tmp_path / "out_single"
    rc = bm.run(["--runs", str(single), "--no-examples", "--out", str(out_single)])
    assert rc == 2
    err = capsys.readouterr().err
    assert "parent folder" in err

    # Run named FAM__baserun beside family FAM with its own baserun:
    # both manifests survive under manifests/runs/ and manifests/decks/.
    root = tmp_path / "group"
    _write_min_run(root / "FAM" / "run1")
    (root / "FAM" / "baserun").mkdir(parents=True)
    (root / "FAM" / "baserun" / "b2mn.dat").write_text("*endphy\n", encoding="ascii")
    _write_min_run(root / "FAM__baserun")

    out = tmp_path / "out_sep"
    rc2 = bm.run(["--runs", str(root), "--no-examples", "--out", str(out)])
    assert rc2 in (0, None)
    run_man = out / "manifests" / "runs" / "group__FAM__baserun.json"
    deck_man = out / "manifests" / "decks" / "group__FAM__baserun.json"
    assert run_man.is_file()
    assert deck_man.is_file()
    assert json.loads(run_man.read_text(encoding="utf-8"))["name"] == "group/FAM__baserun"
    assert json.loads(deck_man.read_text(encoding="utf-8"))["kind"] == "input_deck"
