"""The askthedocs face of the b2mn.dat switch inventory.

The extraction itself (the Fortran read-site census, the b2input.xml
documented defaults, the merged inventory payload, the deterministic
JSON writer) lives in :mod:`askthedocs.switch_inventory`, the
byte-identical twin module both packages ship; each tool builds the
inventory from its own checkout.  This module adds what only askthedocs
does with the result: one searchable store chunk per switch, in the
fixed insert order the store determinism golden depends on.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from askthedocs import store
from askthedocs.switch_inventory import (  # noqa: F401  (re-exports)
    B2INPUT,
    ENTITIES,
    IPMAIN,
    PARSER_CITE,
    SCHEMA,
    census_reads,
    documented_aliases,
    documented_defaults,
    documented_switchgroup_patterns,
    inventory,
    prohibited_switches,
    write_inventory,
)

# the cluster switch chunks are stored under
CLUSTER = "source_switch"

# chunk-store provenance for switch chunks: they describe b2mn.dat
# (every switch can appear there); the file:line citations live in
# the chunk text.  page is None (no page concept); the para-index
# is the position in the sorted switch list.
SOURCE = "b2mn.dat"


def chunk_text(entry: dict[str, Any]) -> str:
    """Citable text for one switch chunk (self-contained provenance)."""
    lines = [f"b2mn.dat switch {entry['switch']}"]
    if entry.get("prohibited"):
        site = entry.get("prohibited_site") or {}
        loc = (f"{site['file']}:{site['line']}"
               if site.get("file") and site.get("line") else IPMAIN)
        msg = entry.get("prohibited_message") or "Obsolete/prohibited switch"
        lines.append(f"status: obsolete/prohibited ({loc}, ipprhp): {msg}")
    default = entry.get("default")
    lines.append(f"default: {default if default is not None else '(not documented)'}")
    if entry.get("alias_of"):
        lines.append(
            f"alias of: {entry['alias_of']} "
            "(canonical wins when non-default; B2.5 reads this alias when "
            "canonical is absent or at its default)")
    if entry.get("aliases"):
        lines.append(
            f"aliases: {', '.join(entry['aliases'])} "
            "(canonical wins when non-default; B2.5 reads an alias when "
            "canonical is absent or at its default)")
    if entry.get("matched_pattern"):
        lines.append(f"documented via wildcard pattern: {entry['matched_pattern']}")
    if entry.get("type"):
        lines.append(f"type: {entry['type']}")
    if entry.get("description"):
        lines.append(f"description: {entry['description']}")
    sites = ", ".join(f"{r['file']}:{r['line']}" for r in entry["reads"])
    lines.append("Fortran reads (SOLPS-ITER/modules/B2.5/src): "
                 + (sites if sites else "(no ipget read site found)"))
    lines.append(f"parsed by {PARSER_CITE} ('name' 'value' pairs -> ipsetc)")
    return "\n".join(lines)


def chunks(inv: dict[str, Any]) -> list[store.Chunk]:
    """One chunk per switch, sorted by name (fixed insert order).

    Chunk IDs are keyed on the switch name (not list position), so
    adding or removing a switch in a future B2.5 commit never shifts
    the chunk IDs of unrelated switches.
    """
    out: list[store.Chunk] = []
    for entry in inv["switches"]:
        out.append(store.Chunk(
            chunk_id=store.make_chunk_id(SOURCE, None, entry["switch"]),
            source=SOURCE,
            cluster=CLUSTER,
            section=entry["switch"],
            page=None,
            text=chunk_text(entry),
        ))
    return out


def default_switches() -> Path:
    """``switches.json`` inside the index home (honors ``--home`` / ``$ASKTHEDOCS_HOME``)."""
    from askthedocs import locate
    return locate.index_home() / "switches.json"
