"""Header bounds, atomic catalog site swap, deck symlink handling, and Windows path tests."""
from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path, PureWindowsPath

import pytest

from solps_reader import ft44, ft46, gmtry

CATALOG = Path(__file__).resolve().parents[1] / "catalog"


def _load_catalog_mod(name: str):
    if str(CATALOG) not in sys.path:
        sys.path.insert(0, str(CATALOG))
    spec = importlib.util.spec_from_file_location(
        f"{name}_e8_test", CATALOG / f"{name}.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _cf_hdr(rtype: str, count: int, name: str) -> str:
    return f"{'*cf:':<8}{rtype:<8}{count:>12}    {name}\n"


def test_gmtry_refuses_non_positive_dims_and_negative_count(tmp_path: Path) -> None:
    p_zero = tmp_path / "b2fgmtry_zero"
    p_zero.write_text(
        "VERSION03.000.000\n" + _cf_hdr("int", 2, "nx,ny") + " 0 4\n",
        encoding="ascii",
    )
    with pytest.raises(gmtry.B2fgmtryFormatError, match="nx=0, ny=4"):
        gmtry.read_b2fgmtry(p_zero)

    p_neg = tmp_path / "b2fgmtry_neg"
    p_neg.write_text(
        "VERSION03.000.000\n"
        + _cf_hdr("int", 2, "nx,ny")
        + " -2 4\n"
        + _cf_hdr("real", 4, "qc")
        + " 1.0 2.0 3.0 4.0\n",
        encoding="ascii",
    )
    with pytest.raises(gmtry.B2fgmtryFormatError, match="nx=-2, ny=4"):
        gmtry.read_b2fgmtry(p_neg)

    p_cnt = tmp_path / "b2fgmtry_cnt"
    p_cnt.write_text(
        "VERSION03.000.000\n" + _cf_hdr("int", -3, "nx,ny"),
        encoding="ascii",
    )
    with pytest.raises(gmtry.B2fgmtryFormatError, match="-3"):
        gmtry.read_b2fgmtry(p_cnt)


def test_ft44_and_ft46_refuse_zero_dimensions(tmp_path: Path) -> None:
    f44 = tmp_path / "fort.44"
    f44.write_text(
        "0 4 20160829\n1 0 0\n D\n*eirene data field dab2 with size 4\n 1 2 3 4\n",
        encoding="ascii",
    )
    with pytest.raises(ft44.Ft44FormatError, match="nx=0, ny=4"):
        ft44.read_ft44(f44)

    f44_sp = tmp_path / "fort.44.sp"
    f44_sp.write_text("2 2 20160829\n-1 0 0\n", encoding="ascii")
    with pytest.raises(ft44.Ft44FormatError, match="natm=-1"):
        ft44.read_ft44(f44_sp)

    f46 = tmp_path / "fort.46"
    f46.write_text("0 20160829\n1 0 0\n D\n", encoding="ascii")
    with pytest.raises(ft46.Ft46FormatError, match="ntri=0"):
        ft46.read_ft46(f46)

    f46_sp = tmp_path / "fort.46.sp"
    f46_sp.write_text("4 20160829\n0 -2 0\n", encoding="ascii")
    with pytest.raises(ft46.Ft46FormatError, match="nmol=-2"):
        ft46.read_ft46(f46_sp)


def test_deck_manifest_allows_external_symlinks_and_skips_unreadable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    bm = _load_catalog_mod("build_manifests")
    db_dir = tmp_path / "SOLPS-ITER" / "modules" / "B2.5" / "Database"
    db_dir.mkdir(parents=True)
    stra = db_dir / "stra.dat"
    weis = db_dir / "weis.dat"
    stra.write_text("standard stra database\n", encoding="utf-8")
    weis.write_text("standard weis database\n", encoding="utf-8")

    root = tmp_path / "runs"
    deck = root / "FAM" / "baserun"
    deck.mkdir(parents=True)
    (deck / "real.dat").write_text("ok", encoding="utf-8")
    (deck / "in_tree_link.dat").symlink_to("real.dat")
    (deck / "broken_outside.dat").symlink_to(tmp_path / "does_not_exist.dat")
    (deck / "stra.dat").symlink_to(stra)
    (deck / "weis.dat").symlink_to(weis)

    # Valid in-tree symlinks, valid external symlinks (such as B2.5/EIRENE
    # database links under $SOLPSTOP), and broken symlinks all succeed cleanly.
    ok_dm = bm.deck_manifest("grp", "FAM", deck, root=root)
    assert "real.dat" in ok_dm["files"]
    assert "in_tree_link.dat" in ok_dm["files"]
    assert "stra.dat" in ok_dm["files"]
    assert "weis.dat" in ok_dm["files"]
    assert ok_dm["files"]["stra.dat"]["bytes"] == stra.stat().st_size
    assert "broken_outside.dat" not in ok_dm["files"]

    # A baserun directory that is itself a symlink outside root is also allowed.
    shared_deck = tmp_path / "shared_baserun"
    shared_deck.mkdir()
    (shared_deck / "fort.30").write_text("mesh\n", encoding="utf-8")
    linked_fam = root / "FAM2"
    linked_fam.mkdir()
    linked_deck = linked_fam / "baserun"
    linked_deck.symlink_to(shared_deck)
    linked_dm = bm.deck_manifest("grp", "FAM2", linked_deck, root=root)
    assert "fort.30" in linked_dm["files"]

    # An unreadable external symlink target is noted and skipped per file
    # instead of dropping the whole family deck manifest.
    unreadable = tmp_path / "unreadable.dat"
    unreadable.write_text("restricted", encoding="utf-8")
    (deck / "restricted.dat").symlink_to(unreadable)
    real_file_entry = bm.file_entry

    def deny_restricted(p: Path) -> dict:
        if p.name == "restricted.dat":
            raise PermissionError(13, "Permission denied", str(p))
        return real_file_entry(p)

    monkeypatch.setattr(bm, "file_entry", deny_restricted)
    partial_dm = bm.deck_manifest("grp", "FAM", deck, root=root)
    err = capsys.readouterr().err
    assert "restricted.dat" not in partial_dm["files"]
    assert "stra.dat" in partial_dm["files"]
    assert "real.dat" in partial_dm["files"]
    assert "note: cannot read" in err
    assert "restricted.dat" in err


def test_build_catalog_swaps_site_atomically(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bc = _load_catalog_mod("build_catalog")
    out = tmp_path / "out"
    (out / "manifests").mkdir(parents=True)
    site = out / "site"
    site.mkdir(parents=True)
    (site / "index.html").write_text("OLD-SITE", encoding="utf-8")

    (out / "index.json").write_text(
        json.dumps({"groups": [], "runs": [], "comparisons": [], "recorded_comparisons": []}),
        encoding="utf-8",
    )
    (out / "switchsets.json").write_text(
        json.dumps({
            "schema": "1",
            "runs": {},
            "absent": {},
            "inverted_index": {},
            "family_decks": {},
            "provenance": {
                "inventory": {
                    "origin": "test",
                    "schema": "1",
                    "md5": "0" * 32,
                }
            },
            "counts": {
                "runs": 0,
                "runs_with_b2mn": 0,
                "runs_without_b2mn": 0,
                "distinct_switches_set": 0,
                "entries": 0,
                "same": 0,
                "differs": 0,
                "no_default_in_inventory": 0,
                "unknown_to_inventory": 0,
            },
            "note": "test",
        }),
        encoding="utf-8",
    )

    # Mid-build failure leaves the old site intact and cleans staging.
    orig_switches = bc.build_switches_page
    seen_during_build: list[str] = []

    def fail_at_end(ss, digest):
        seen_during_build.append((site / "index.html").read_text(encoding="utf-8"))
        raise RuntimeError("boom mid-build")

    monkeypatch.setattr(bc, "build_switches_page", fail_at_end)
    monkeypatch.setattr(sys, "argv", ["build_catalog.py", "--out", str(out)])
    with pytest.raises(RuntimeError, match="boom mid-build"):
        bc.main()
    assert seen_during_build == ["OLD-SITE"]
    assert (site / "index.html").read_text(encoding="utf-8") == "OLD-SITE"
    assert not list(out.glob(".site-staging-*"))

    # Successful build keeps old site visible until the final swap.
    seen_during_build.clear()

    def watch_then_render(ss, digest):
        seen_during_build.append((site / "index.html").read_text(encoding="utf-8"))
        return orig_switches(ss, digest)

    monkeypatch.setattr(bc, "build_switches_page", watch_then_render)
    bc.main()
    assert seen_during_build == ["OLD-SITE"]
    new_html = (site / "index.html").read_text(encoding="utf-8")
    assert new_html != "OLD-SITE" and "<!DOCTYPE html>" in new_html
    assert not list(out.glob(".site-staging-*"))
    assert not list(out.glob(".site-old-*"))


def test_windows_relpath_fallback_and_forward_slash_run_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bd = _load_catalog_mod("build_diff_decks")
    bm = _load_catalog_mod("build_manifests")

    a = tmp_path / "run_a" / "b2fstate"
    a.parent.mkdir(parents=True)
    a.write_text("", encoding="utf-8")

    def cross_drive_relpath(_p, _base):
        raise ValueError("path is on mount 'D:', start on mount 'C:'")

    monkeypatch.setattr(os.path, "relpath", cross_drive_relpath)
    assert bd._rel_or_abs(a, tmp_path) == str(a.resolve())

    # Simulate Windows-shaped relative_to returning backslashes.
    class FakeWinRunPath:
        def relative_to(self, _root):
            return PureWindowsPath("FAM\\sub\\run1")

    fake_root = tmp_path / "root"
    fake_root.mkdir()
    analysis = {
        "files": {},
        "gate": {"verdict": "skip", "reason": "none"},
    }
    m = bm.build_manifest(FakeWinRunPath(), fake_root, "mygrp", analysis)
    assert m["name"] == "mygrp/FAM/sub/run1"
    assert "\\" not in m["name"]


def test_build_catalog_interrupt_restores_old_site_and_sweeps_stale_staging(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import socket
    import subprocess
    import time

    bc = _load_catalog_mod("build_catalog")
    out = tmp_path / "out"
    (out / "manifests").mkdir(parents=True)
    site = out / "site"
    site.mkdir(parents=True)
    (site / "index.html").write_text("OLD-SITE", encoding="utf-8")
    (out / "index.json").write_text(
        json.dumps({"groups": [], "runs": [], "comparisons": [], "recorded_comparisons": []}),
        encoding="utf-8",
    )
    (out / "switchsets.json").write_text(
        json.dumps({
            "schema": "1",
            "runs": {},
            "absent": {},
            "inverted_index": {},
            "family_decks": {},
            "provenance": {"inventory": {"origin": "test", "schema": "1", "md5": "0" * 32}},
            "counts": {
                "runs": 0, "runs_with_b2mn": 0, "runs_without_b2mn": 0,
                "distinct_switches_set": 0, "entries": 0, "same": 0,
                "differs": 0, "no_default_in_inventory": 0, "unknown_to_inventory": 0,
            },
            "note": "test",
        }),
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "argv", ["build_catalog.py", "--out", str(out)])

    # 1. KeyboardInterrupt before the first rename: staging goes, live site stays.
    orig_switches = bc.build_switches_page

    def ki_before(_ss, _digest):
        raise KeyboardInterrupt("ctrl-c")

    monkeypatch.setattr(bc, "build_switches_page", ki_before)
    with pytest.raises(KeyboardInterrupt):
        bc.main()
    assert (site / "index.html").read_text(encoding="utf-8") == "OLD-SITE"
    assert not list(out.glob(".site-staging-*"))

    # 2. KeyboardInterrupt between the two renames: old site is put back FIRST,
    #    then staging goes, so live site stands whole.
    monkeypatch.setattr(bc, "build_switches_page", orig_switches)
    real_replace = os.replace
    calls = {"n": 0}

    def ki_between(src, dst):
        calls["n"] += 1
        if calls["n"] == 2:
            raise KeyboardInterrupt("ctrl-c between renames")
        return real_replace(src, dst)

    monkeypatch.setattr(bc.os, "replace", ki_between)
    with pytest.raises(KeyboardInterrupt):
        bc.main()
    monkeypatch.setattr(bc.os, "replace", real_replace)
    assert (site / "index.html").read_text(encoding="utf-8") == "OLD-SITE"
    assert not list(out.glob(".site-staging-*"))
    assert not list(out.glob(".site-old-*"))

    # 3. Sweep rules: dead local pid and old (>1d) other-host folder are swept;
    #    fresh other-host folder and live local pid stay; live site untouched.
    host = socket.gethostname()
    gone = subprocess.Popen([sys.executable, "-c", "pass"])
    gone.wait()
    dead_local = out / f".site-staging-{host}-{gone.pid}"
    old_other = out / ".site-staging-login99.cluster-4242"
    fresh_other = out / ".site-staging-login99.cluster-4243"
    for d in (dead_local, old_other, fresh_other):
        d.mkdir()
        (d / "index.html").write_text("stale", encoding="utf-8")
    two_days = time.time() - 2 * 86400
    os.utime(old_other, (two_days, two_days))

    bc.main()
    assert not dead_local.exists()
    assert not old_other.exists()
    assert fresh_other.exists()
    assert (site / "index.html").is_file()
    assert "<!DOCTYPE html>" in (site / "index.html").read_text(encoding="utf-8")
