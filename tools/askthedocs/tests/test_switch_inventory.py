"""The switch-inventory twin gate, askthedocs side.

The extraction module is byte-identical with solps_reader's copy; the
gate test below fails the suite when one copy changes without the
other (the reader side carries the same gate, so whichever suite
runs catches a one-sided change).  The extraction semantics
themselves are pinned end to end by the store-build and corpus
suites; the reader side pins the freshness and classification units.
"""

from __future__ import annotations

from pathlib import Path

from askthedocs import switch_inventory

TWIN = (Path(__file__).resolve().parents[2] / "solps-reader" / "src"
        / "solps_reader" / "switch_inventory.py")
MINE = Path(__file__).resolve().parents[1] / "src" / "askthedocs" / "switch_inventory.py"


def test_the_twin_module_is_byte_identical():
    """Both copies are read from the checkout, never from an installed
    one: an install made before a change to one twin would hide it."""
    if not TWIN.is_file():
        import pytest
        pytest.skip("the sibling package is not beside this one")
    assert MINE.read_bytes() == TWIN.read_bytes(), (
        "the switch-inventory twins diverged: change both or neither")


def test_the_askthedocs_face_reexports_the_twin():
    # the names earlier callers used on askthedocs.switches keep
    # resolving (setup counts entries, state fingerprints the two
    # documentation files, the build writes the payload)
    from askthedocs import switches
    for name in ("inventory", "write_inventory", "census_reads",
                 "documented_aliases", "documented_defaults",
                 "documented_switchgroup_patterns", "prohibited_switches",
                 "B2INPUT", "ENTITIES", "IPMAIN", "PARSER_CITE", "SCHEMA"):
        assert getattr(switches, name) is getattr(switch_inventory, name)


def test_census_skips_comments_and_missing_module_raises_value_error(tmp_path: Path):
    import pytest

    src = tmp_path / "modules" / "B2.5" / "src"
    src.mkdir(parents=True)
    (src / "demo.F").write_text(
        "c call ipgeti('skip_c', a)\n"
        "! call ipgeti('skip_bang', a)\n"
        "      call ipgeti('keep_a', a); call ipgetr('keep_b', b) ! call ipgeti('skip_tail', c)\n"
        "      call ipgetr('b2tral_amfact_'//chns, x)\n"
        "      call ipgeti('b2npmo_b2sifr_', v)\n",
        encoding="ascii",
    )
    assert sorted(switch_inventory.census_reads(tmp_path)) == [
        "b2npmo_b2sifr_", "keep_a", "keep_b"
    ]

    doc = src / "documentation"
    doc.mkdir()
    (doc / "b2input.xml").write_text("<modules></modules>\n", encoding="utf-8")
    with pytest.raises(ValueError, match="b2mn.dat"):
        switch_inventory.documented_defaults(tmp_path)


def test_prohibited_switches_and_chunk_text(tmp_path: Path):
    from askthedocs import switches

    src = tmp_path / "modules" / "B2.5" / "src"
    (src / "utility").mkdir(parents=True)
    (src / "documentation").mkdir(parents=True)
    (src / "utility" / "b2mod_ipmain.F").write_text(
        "      subroutine ipprhp ()\n"
        "      select case (ipnam(ip))\n"
        "      case ('b2trcl_conductive limit')\n"
        "        write (*,'(a)') 'Prohibited switch',\n"
        "     &   trim(ipnam(ip)),'Use b2trcl_conductive_limit instead'\n"
        "      case ('eirene_lhalpha')\n"
        "        write (*,'(a)') 'Prohibited switch',\n"
        "     &   trim(ipnam(ip)),'Use \"DEFINE_LINES\" in block 12 '//\n"
        "     &   'of Eirene input file instead'\n"
        "      case ('b2agdr_redef_pbs','b2mndr_redef_pbs')\n"
        "        write (*,'(a)') 'Prohibited switch',\n"
        "     &   trim(ipnam(ip)),'Deprecated, '//\n"
        "     &   're-run b2ag using \"b2agdr_redef_gmtry\"'\n"
        "      case default\n"
        "        prohib = .false.\n"
        "      end select\n"
        "      end subroutine ipprhp\n",
        encoding="ascii",
    )
    (src / "documentation" / "b2input.xml").write_text(
        "<modules><module name='b2mn.dat'>\n"
        "<switch><name>eirene_lhalpha</name><default>1</default>"
        "<type>integer</type><description>old</description></switch>\n"
        "</module></modules>\n",
        encoding="utf-8",
    )
    prohib = switch_inventory.prohibited_switches(tmp_path)
    assert sorted(prohib) == [
        "b2agdr_redef_pbs",
        "b2mndr_redef_pbs",
        "b2trcl_conductive limit",
        "eirene_lhalpha",
    ]
    assert prohib["b2trcl_conductive limit"]["message"] == (
        "Use b2trcl_conductive_limit instead"
    )
    assert prohib["eirene_lhalpha"]["message"] == (
        'Use "DEFINE_LINES" in block 12 of Eirene input file instead'
    )
    inv = switch_inventory.inventory(tmp_path)
    assert inv["counts"]["prohibited"] == 4
    by_name = {s["switch"]: s for s in inv["switches"]}
    assert by_name["b2trcl_conductive limit"]["prohibited"] is True
    assert by_name["eirene_lhalpha"]["prohibited"] is True
    txt = switches.chunk_text(by_name["eirene_lhalpha"])
    assert "status: obsolete/prohibited" in txt
    assert 'Use "DEFINE_LINES" in block 12' in txt


def test_wildcard_patterns_and_switchgroup_guard(tmp_path: Path):
    from askthedocs import switches

    src = tmp_path / "modules" / "B2.5" / "src"
    (src / "documentation").mkdir(parents=True)
    (src / "demo.F").write_text(
        "      call ipgetr('b2tqna_alfa1', a)\n"
        "      call ipgeti('b2nxfx_iout', i)\n"
        "      call ipgeti('eirene_mystery', j)\n"
        "      call ipgeti('b2mndr_mystery', k)\n"
        "      call ipgeti('b2foo_x_bar', m)\n",
        encoding="ascii",
    )
    (src / "documentation" / "b2input.xml").write_text(
        "<modules><module name='b2mn.dat'>\n"
        "<switch><name>b2tqna_alfa*</name><default>0.0</default>"
        "<type>real</type><description>alfa coeff</description></switch>\n"
        "<switchgroup><name>b2._iout</name>"
        "<description>per-routine debug output</description>"
        "<switch><name>b2wdat_iout</name><default>0</default>"
        "<type>integer</type></switch></switchgroup>\n"
        "<switchgroup><name>eirene_*</name>"
        "<description>heading only</description>"
        "<switch><name>eirene_na_min</name><default>0</default></switch>"
        "</switchgroup>\n"
        "<switchgroup><name>b2mndr_*</name>"
        "<description>heading only</description>"
        "<switch><name>b2mndr_na_eps</name><default>1e-5</default></switch>"
        "</switchgroup>\n"
        "<switchgroup><name>b2foo_*_bar</name>"
        "<description>mixed defaults</description>"
        "<switch><name>b2foo_a_bar</name><default>0</default></switch>"
        "<switch><name>b2foo_b_bar</name><default>1</default></switch>"
        "</switchgroup>\n"
        "</module></modules>\n",
        encoding="utf-8",
    )
    inv = switch_inventory.inventory(tmp_path)
    by_name = {s["switch"]: s for s in inv["switches"]}
    assert by_name["b2tqna_alfa1"]["documented"] is True
    assert by_name["b2tqna_alfa1"]["default"] == "0.0"
    assert by_name["b2tqna_alfa1"]["matched_pattern"] == "b2tqna_alfa*"
    assert by_name["b2nxfx_iout"]["documented"] is True
    assert by_name["b2nxfx_iout"]["default"] == "0"
    assert by_name["b2nxfx_iout"]["matched_pattern"] == "b2._iout"
    # Broad heading groups and mixed-default groups never falsely match
    assert by_name["eirene_mystery"]["documented"] is False
    assert by_name["b2mndr_mystery"]["documented"] is False
    assert by_name["b2foo_x_bar"]["documented"] is False
    assert "documented via wildcard pattern: b2tqna_alfa*" in switches.chunk_text(
        by_name["b2tqna_alfa1"]
    )


def test_documented_aliases_and_chunk_text(tmp_path: Path):
    import pytest
    from askthedocs import switches

    src = tmp_path / "modules" / "B2.5" / "src"
    (src / "documentation").mkdir(parents=True)
    (src / "demo.F").write_text(
        "      call ipgeti('eirene_ionising_core', ic)\n"
        "      if (ic.eq.0)\n"
        "     >  call ipgeti('eirene_ionizing_core', ic)\n",
        encoding="ascii",
    )
    (src / "documentation" / "b2input.xml").write_text(
        "<modules><module name='b2mn.dat'>\n"
        "<switch><name>eirene_ionising_core</name><default>0</default>"
        "<type>integer</type>"
        "<description>First line.<br/>'eirene_ionizing_core' is an alias for "
        "this switch. This is an alias for eirene_ionising_core. "
        "al-two is an alias for this switch. foo.bar_1 is an alias for this "
        "switch. `al_bt` is an alias for this switch. (al_par) is an alias "
        "for this switch. Switch<tt>al_tt</tt> is an alias for this switch."
        "</description></switch>\n"
        "<switch><name>pat_*_x</name><default>1</default>"
        "<description>al_pat is an alias for pat_*_x.</description></switch>\n"
        "<switch><name>pat_..</name><default>2</default>"
        "<description>'al_dot' is an alias for 'pat_..'.</description></switch>\n"
        "<switchgroup><name>b2news_fac*</name>"
        "<description>b2news_facExB_tanh_a is an alias for b2news_fac_ExB_tanh_a. "
        "It is an alias for b2news_fac_ExB_tanh_a, which is an alias for "
        "b2news_fac_ExB_tanh_a; the former is an alias for b2news_fac_ExB_tanh_a."
        "</description>"
        "<switch><name>b2news_fac_ExB_tanh_a</name><default>0.0</default>"
        "<type>real</type></switch>"
        "</switchgroup>\n"
        "</module></modules>\n",
        encoding="utf-8",
    )
    aliases = switch_inventory.documented_aliases(tmp_path)
    assert aliases == {
        "eirene_ionizing_core": "eirene_ionising_core",
        "al_bt": "eirene_ionising_core",
        "al_par": "eirene_ionising_core",
        "al_tt": "eirene_ionising_core",
        "al_pat": "pat_*_x",
        "al_dot": "pat_..",
        "b2news_facexb_tanh_a": "b2news_fac_exb_tanh_a",
    }
    inv = switch_inventory.inventory(tmp_path)
    by_name = {s["switch"]: s for s in inv["switches"]}
    assert by_name["eirene_ionizing_core"]["documented"] is True
    assert by_name["eirene_ionizing_core"]["default"] == "0"
    assert by_name["eirene_ionizing_core"]["alias_of"] == "eirene_ionising_core"
    assert "eirene_ionizing_core" in by_name["eirene_ionising_core"]["aliases"]
    assert by_name["b2news_facexb_tanh_a"]["default"] == "0.0"
    assert "alias of: eirene_ionising_core" in switches.chunk_text(
        by_name["eirene_ionizing_core"]
    )
    assert "canonical wins when non-default" in switches.chunk_text(
        by_name["eirene_ionizing_core"]
    )
    assert "aliases:" in switches.chunk_text(by_name["eirene_ionising_core"])

    # Switch chunk IDs are keyed on switch name, so adding/removing another
    # switch before it never shifts unrelated chunk IDs (P2-9).
    chunks_before = {c.section: c.chunk_id for c in switches.chunks(inv)}
    inv_plus = dict(inv, switches=[
        {"switch": "aaa_inserted_first", "default": "0", "type": None,
         "description": None, "documented": True, "reads": []},
        *inv["switches"],
    ])
    chunks_after = {c.section: c.chunk_id for c in switches.chunks(inv_plus)}
    for name, cid in chunks_before.items():
        assert chunks_after[name] == cid

    # Conflicting alias targets emit a warning and keep first target.
    (src / "documentation" / "b2input.xml").write_text(
        "<modules><module name='b2mn.dat'>\n"
        "<switch><name>canon_a</name><default>0</default>"
        "<description>'al_dup' is an alias for this switch.</description></switch>\n"
        "<switch><name>canon_b</name><default>1</default>"
        "<description>'al_dup' is an alias for this switch.</description></switch>\n"
        "</module></modules>\n",
        encoding="utf-8",
    )
    with pytest.warns(UserWarning, match="al_dup"):
        dup = switch_inventory.documented_aliases(tmp_path)
    assert dup == {"al_dup": "canon_a"}
