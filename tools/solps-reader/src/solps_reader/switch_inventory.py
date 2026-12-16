"""The b2mn.dat switch inventory, read from the B2.5 source tree.

"b2mn.dat switches" are the free-format ``'name' 'value'`` pairs that
``b2mnds`` reads from its formatted input unit (the b2mn.dat file) and
stores via ``ipsetc``:

* parser      : SOLPS-ITER/modules/B2.5/src/driver/b2mnds.F:235-242.
  Every non-comment line (``is_comment``: blank or first char ``*``,
  ``!``, ``#``; utility/is_comment.F:5-9) whose space-stripped form
  starts with ``'`` is read as two strings and passed to ``ipsetc``.
* consumption : the values are read back wherever B2.5 calls the
  ``ipgetc``/``ipgeti``/``ipgetr`` wrappers (utility/ipgeti.F,
  utility/ipgetr.F, b2mod_ipmain.F:106).  A census of those call
  sites is the "Fortran location that reads it"; the wrappers return
  the caller's pre-set variable unchanged when the switch is absent
  (b2mod_ipmain.F:141), so the code-side default lives at the call
  site, not in this table.
* defaults    : documentation/b2input.xml, module ``b2mn.dat``
  (the GUI editor's switch reference): ``<switch>`` elements with
  ``<name>/<default>/<type>/<description>``.  Its DTD pulls external
  entities (xhtml-symbol.ent), so the file is entity-expanded before
  ElementTree parses it.  Wildcard ``<switch>`` names containing ``*``
  or ``.`` (e.g. ``b2tqna_alfa*``, ``b2tral_amfact_***``) match
  concrete switch names when no exact ``<switch>`` entry exists;
  guarded ``<switchgroup>`` patterns with a non-empty literal suffix
  and a single uniform child default (e.g. ``b2._iout``) also supply
  defaults for Fortran-verified read sites without expanding broad
  heading names like ``eirene_*`` or ``b2mndr_*`` as wildcards.
* prohibited  : utility/b2mod_ipmain.F, subroutine ``ipprhp``.  B2.5
  aborts via ``xerrab`` when any switch listed in ``ipprhp`` is set
  in ``b2mn.dat``; each case carries its obsolete/replacement message.
* aliases     : accepted alternate spellings / legacy names documented
  in ``b2input.xml`` descriptions (``'<alias>' is an alias for this
  switch`` and ``<alias> is an alias for <canonical>``).  Each alias
  inherits its canonical switch's documented default/type/description
  and records ``alias_of``.  In B2.5 Fortran, all seven aliases sit
  behind ``if (v.eq.<default>) call ipget*(alias, v)``: a non-default
  canonical wins, while a canonical absent or at its default lets the
  alias take effect.

Universe = union(census names, b2input.xml b2mn.dat names, documented
aliases, ipprhp prohibited names), sorted.
The output is deterministic: sorted structures, a fixed JSON shape,
no timestamps, no machine paths.  The same source tree always yields
the same bytes.

This module is stdlib-only by design.  It ships as byte-identical
copies inside both packages (askthedocs, solps-reader), so each tool
builds the inventory from its own checkout without importing the
other.  Change one copy, change both: a suite test in each package
fails when the two diverge.
"""

from __future__ import annotations

import json
import re
import warnings
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

SCHEMA = "askthedocs-switches/1"

# Bump whenever extraction semantics change (wildcards, ipprhp, aliases,
# READ_CALL) so every cached inventory and B2.5 reading-check count
# record invalidates automatically without altering the JSON SCHEMA id.
EXTRACTION_VERSION = 3

# repo-relative anchors (SOLPS-ITER)
B2_SRC = "modules/B2.5/src"
B2INPUT = "modules/B2.5/src/documentation/b2input.xml"
ENTITIES = "modules/B2.5/src/documentation/xhtml-symbol.ent"
IPMAIN = "modules/B2.5/src/utility/b2mod_ipmain.F"
PARSER_CITE = "modules/B2.5/src/driver/b2mnds.F:235-242"

# ipget[cir] call sites carrying a literal switch name.  Case-
# insensitive (Fortran); measured 2026-09-24: 1,916 of 1,921 call
# lines carry the quoted literal on the same line.  The other 5 are
# the wrapper definitions themselves, which yield no literal.  The
# negative lookahead rejects Fortran string-concatenation prefixes like
# ``'b2tral_amfact_'//chns`` while keeping genuine trailing-underscore
# switch names like ``'b2npmo_b2sifr_'``.
READ_CALL = re.compile(
    r"\bipget[cir]\s*\(\s*'([^']+)'(?!\s*//)", re.IGNORECASE)

# extensions walked for the census (B2.5 fixed-form .F + .F90)
FORTRAN_EXTS = frozenset({".F", ".F90"})

_ALIAS_FOR_THIS = re.compile(
    r"(?<![A-Za-z0-9_.-])(['\"`(]?)([A-Za-z0-9_]+)(['\"`)]?)"
    r"\s+is\s+an\s+alias\s+for\s+this\s+switch\b",
    re.IGNORECASE,
)
_ALIAS_FOR_NAMED = re.compile(
    r"(?<![A-Za-z0-9_.-])(['\"`(]?)([A-Za-z0-9_]+)(['\"`)]?)"
    r"\s+is\s+an\s+alias\s+for\s+"
    r"(['\"`(]?)([A-Za-z0-9_.*]+)(['\"`)]?)",
    re.IGNORECASE,
)


def _element_text(el: ET.Element | None) -> str:
    """Return normalized text across *el* and any inline child tags."""
    if el is None:
        return ""
    return " ".join(" ".join(el.itertext()).split())


def _is_alias_token(token: str, opening: str, closing: str) -> bool:
    """Accept an alias token only when explicitly quoted/backticked or
    carrying a switch-like character (``_`` or digit), preventing prose
    words like ``this``, ``it``, ``which``, or ``former`` from matching."""
    if not token:
        return False
    quoted = opening in ("'", '"', "`") and closing == opening
    return quoted or "_" in token or any(ch.isdigit() for ch in token)

_SUB_IPPRHP_START = re.compile(r"^\s*subroutine\s+ipprhp\b", re.IGNORECASE)
_SUB_IPPRHP_END = re.compile(
    r"^\s*end\s*(?:subroutine(?:\s+ipprhp)?)?\s*$", re.IGNORECASE)
_CASE_STMT = re.compile(r"^\s*case\s*\((.*)\)\s*$", re.IGNORECASE)
_CASE_DEFAULT = re.compile(r"^\s*case\s+default\b", re.IGNORECASE)
_END_SELECT = re.compile(r"^\s*end\s*select\b", re.IGNORECASE)
_TRIM_IPNAM = re.compile(r"trim\s*\(\s*ipnam\s*\(\s*ip\s*\)\s*\)", re.IGNORECASE)
_QUOTED_LIT = re.compile(r"'((?:[^']|'')*)'")


def is_wildcard_pattern(name: str) -> bool:
    """True when a b2input.xml switch or switchgroup name uses ``*`` or
    ``.`` as a wildcard placeholder."""
    return "*" in name or "." in name


def compile_switch_pattern(pattern: str) -> re.Pattern[str]:
    """Compile a b2input.xml wildcard pattern (``*`` and ``.`` runs both
    match any sequence of characters) into an anchored regex."""
    parts = re.split(r"[.*]+", pattern)
    return re.compile("^" + ".*".join(re.escape(p) for p in parts) + "$")


def _pattern_specificity(pattern: str) -> tuple[int, str]:
    """Sort key preferring the most literal characters, then lexicographic."""
    return (-len(re.sub(r"[.*]+", "", pattern)), pattern)


def match_wildcard(
    name: str,
    patterns: dict[str, dict[str, Any]],
) -> tuple[str, dict[str, Any]] | None:
    """Return ``(pattern, row)`` for the most specific wildcard pattern
    matching *name*, or ``None`` if none matches."""
    if not patterns or is_wildcard_pattern(name):
        return None
    for pat in sorted(patterns, key=_pattern_specificity):
        if compile_switch_pattern(pat).fullmatch(name):
            return pat, patterns[pat]
    return None


def compile_inventory_wildcards(
    switches: list[dict[str, Any]],
) -> list[tuple[re.Pattern[str], str, dict[str, Any]]]:
    """Compile wildcard ``<switch>`` rows from an inventory payload,
    ordered most-specific first, for runtime matching of dynamic switch
    names (e.g. ``b2tral_amfact_000`` -> ``b2tral_amfact_***``)."""
    rows = [s for s in switches
            if is_wildcard_pattern(s["switch"]) and not s.get("prohibited")]
    rows.sort(key=lambda s: _pattern_specificity(s["switch"]))
    return [(compile_switch_pattern(s["switch"]), s["switch"], s)
            for s in rows]


def lookup_switch(
    name: str,
    by_name: dict[str, dict[str, Any]],
    wildcards: list[tuple[re.Pattern[str], str, dict[str, Any]]],
) -> dict[str, Any] | None:
    """Exact inventory lookup first; fall back to compiled wildcard
    ``<switch>`` rows when *name* has no exact entry."""
    exact = by_name.get(name)
    if exact is not None:
        return exact
    if is_wildcard_pattern(name):
        return None
    for rx, _pat, row in wildcards:
        if rx.fullmatch(name):
            return row
    return None


def _strip_fortran_comment(line: str, fixed_form: bool) -> str:
    """Return the active code prefix of a Fortran source line.

    Fixed-form files (``.F``) treat ``c``, ``C``, and ``*`` in column 1 as
    full-line comments; both fixed- and free-form files treat ``!`` outside
    single- or double-quoted string literals as a trailing comment.
    """
    if fixed_form and line[:1] in ("c", "C", "*"):
        return ""
    quote: str | None = None
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if quote is not None:
            if ch == quote:
                if i + 1 < n and line[i + 1] == quote:
                    i += 2
                    continue
                quote = None
        else:
            if ch in ("'", '"'):
                quote = ch
            elif ch == "!":
                return line[:i]
        i += 1
    return line


def census_reads(iter_repo: Path) -> dict[str, list[dict[str, Any]]]:
    """Switch name -> sorted read sites ``[{"file", "line"}, ...]``.

    *iter_repo* is the SOLPS-ITER repo root; files are walked in
    sorted order and reported repo-relative, so the census (and the
    chunks built from it) is deterministic.
    """
    reads: dict[str, list[dict[str, Any]]] = {}
    src_root = iter_repo / B2_SRC
    for path in sorted(p for p in src_root.rglob("*")
                       if p.suffix in FORTRAN_EXTS):
        rel = path.relative_to(iter_repo).as_posix()
        fixed_form = path.suffix == ".F"
        with open(path, encoding="utf-8", errors="replace") as fh:
            for lineno, line in enumerate(fh, 1):
                code = _strip_fortran_comment(line, fixed_form)
                if not code:
                    continue
                for m in READ_CALL.finditer(code):
                    name = m.group(1).strip().lower()  # ipsetc lowercases
                    reads.setdefault(name, []).append(
                        {"file": rel, "line": lineno})
    for sites in reads.values():
        sites.sort(key=lambda s: (s["file"], s["line"]))
    return reads


def _join_fixed_form_statements(
    lines: list[tuple[int, str]],
) -> list[tuple[int, str]]:
    """Join fixed-form Fortran continuation lines (non-blank, non-'0'
    character in column 6) onto their leading statement, returning
    ``[(start_lineno, statement_text), ...]``."""
    stmts: list[tuple[int, str]] = []
    for lineno, raw in lines:
        code = _strip_fortran_comment(raw, fixed_form=True).rstrip()
        if not code.strip():
            continue
        is_cont = (
            len(code) > 5
            and code[:5].strip() == ""
            and code[5] not in (" ", "0")
        )
        if is_cont and stmts:
            prev_line, prev_text = stmts[-1]
            stmts[-1] = (prev_line, prev_text + " " + code[6:].lstrip())
        else:
            stmts.append((lineno, code))
    return stmts


def _extract_ipprhp_message(stmt: str) -> str | None:
    """Extract the replacement/deprecation message printed after
    ``trim(ipnam(ip))`` in an ``ipprhp`` ``write`` statement."""
    m = _TRIM_IPNAM.search(stmt)
    if m is None:
        return None
    tail = stmt[m.end():]
    parts = [lit.replace("''", "'") for lit in _QUOTED_LIT.findall(tail)]
    if not parts:
        return None
    msg = " ".join("".join(parts).split())
    return msg or None


def prohibited_switches(iter_repo: Path) -> dict[str, dict[str, Any]]:
    """Switch name -> ``{"file", "line", "message"}`` for every switch
    listed in ``subroutine ipprhp`` of ``b2mod_ipmain.F``.

    Returns an empty dict when ``b2mod_ipmain.F`` is absent (e.g. a
    minimal synthetic checkout without B2.5 utility sources).
    """
    path = iter_repo / IPMAIN
    if not path.is_file():
        return {}
    body: list[tuple[int, str]] = []
    in_sub = False
    with open(path, encoding="utf-8", errors="replace") as fh:
        for lineno, line in enumerate(fh, 1):
            code = _strip_fortran_comment(line, fixed_form=True)
            if not in_sub:
                if _SUB_IPPRHP_START.match(code):
                    in_sub = True
                continue
            if _SUB_IPPRHP_END.match(code):
                break
            body.append((lineno, line))

    out: dict[str, dict[str, Any]] = {}
    current_cases: list[str] = []
    for lineno, stmt in _join_fixed_form_statements(body):
        if _CASE_DEFAULT.match(stmt) or _END_SELECT.match(stmt):
            current_cases = []
            continue
        cm = _CASE_STMT.match(stmt)
        if cm:
            current_cases = []
            for raw_name in _QUOTED_LIT.findall(cm.group(1)):
                name = raw_name.replace("''", "'").strip().lower()
                if not name:
                    continue
                current_cases.append(name)
                out.setdefault(name, {
                    "file": IPMAIN,
                    "line": lineno,
                    "message": "Obsolete/prohibited switch",
                })
            continue
        if current_cases:
            msg = _extract_ipprhp_message(stmt)
            if msg:
                for name in current_cases:
                    out[name]["message"] = msg
    return out


def _expand_entities(xml_text: str, ent_text: str) -> str:
    """Drop the DOCTYPE and expand the xhtml-symbol entities inline.

    ElementTree has no external-DTD support (``undefined entity
    &alpha;`` on the raw file, measured 2026-09-24); the entity
    definitions ship beside the XML and are plain ``<!ENTITY n "v">``.
    """
    entmap = dict(re.findall(r'<!ENTITY\s+(\w+)\s+"([^"]*)"\s*>', ent_text))
    text = re.sub(r"<!DOCTYPE[^>]*\[.*?\]>\s*|<!DOCTYPE[^>]*>\s*",
                  "", xml_text, flags=re.S)
    return re.sub("&(\\w+);",
                  lambda m: entmap.get(m.group(1), m.group(0)), text)


def _load_b2mn_module(iter_repo: Path) -> ET.Element:
    xml_path = iter_repo / B2INPUT
    ent_path = iter_repo / ENTITIES
    expanded = _expand_entities(
        xml_path.read_text(encoding="utf-8"),
        ent_path.read_text(encoding="utf-8") if ent_path.is_file() else "")
    root = ET.fromstring(expanded)
    module = next(
        (m for m in root.findall("module") if m.get("name") == "b2mn.dat"),
        None,
    )
    if module is None:
        raise ValueError(f"{xml_path}: missing <module name='b2mn.dat'> element")
    return module


def documented_defaults(iter_repo: Path) -> dict[str, dict[str, Any]]:
    """Switch name -> {"default", "type", "description"} from
    b2input.xml's b2mn.dat module (names lowercased like ipsetc).

    Duplicate names keep their FIRST occurrence (measured 2026-09-24:
    621 elements, 621 distinct names, no conflicting defaults).
    """
    module = _load_b2mn_module(iter_repo)
    out: dict[str, dict[str, Any]] = {}
    for sw in module.findall(".//switch"):
        name = (sw.findtext("name") or "").strip().lower()
        if not name or name in out:
            continue
        out[name] = {
            "default": (sw.findtext("default") or "").strip() or None,
            "type": (sw.findtext("type") or "").strip() or None,
            "description":
                " ".join((sw.findtext("description") or "").split()) or None,
        }
    return out


def documented_switchgroup_patterns(
    iter_repo: Path,
) -> dict[str, dict[str, Any]]:
    """Guarded wildcard ``<switchgroup>`` patterns from ``b2input.xml``.

    Most ``<switchgroup>`` names in ``b2input.xml`` are broad display
    headings (``eirene_*``, ``b2mndr_*``, ``b2stbc_*``, ``b2ux*``) whose
    concrete ``<switch>`` children are enumerated explicitly.  Treating
    those headings as wildcards would attach wrong defaults/descriptions
    to unrelated switches and hide typos.  Only groups that carry:
      1. a wildcard (``*`` or ``.``) with a non-empty literal suffix
         after the wildcard (e.g. ``b2._iout``), AND
      2. a single uniform ``<default>`` across all concrete child
         ``<switch>`` elements
    are returned here, and callers apply them only to Fortran-verified
    read sites.
    """
    module = _load_b2mn_module(iter_repo)
    out: dict[str, dict[str, Any]] = {}
    for sg in module.findall(".//switchgroup"):
        name = (sg.findtext("name") or "").strip().lower()
        if not name or name in out or not is_wildcard_pattern(name):
            continue
        if name.endswith(("*", ".")):
            continue
        kids = sg.findall("switch")
        if not kids:
            continue
        defaults = {(k.findtext("default") or "").strip() or None for k in kids}
        defaults.discard(None)
        if len(defaults) != 1:
            continue
        types = {(k.findtext("type") or "").strip() or None for k in kids}
        types.discard(None)
        out[name] = {
            "default": next(iter(defaults)),
            "type": next(iter(types)) if len(types) == 1 else None,
            "description":
                " ".join((sg.findtext("description") or "").split()) or None,
        }
    return out


def documented_aliases(iter_repo: Path) -> dict[str, str]:
    """Alias name -> canonical switch name parsed from ``b2input.xml``
    descriptions in module ``b2mn.dat`` (names lowercased like ipsetc).

    Recognizes the two prose conventions B2.5 uses in ``b2input.xml``:
      1. ``'<alias>' is an alias for this switch.`` inside a ``<switch>``
         description (e.g. ``eirene_ionizing_core`` -> ``eirene_ionising_core``),
      2. ``<alias> is an alias for <canonical>`` inside a ``<switch>`` or
         ``<switchgroup>`` description (e.g. ``b2news_facExB_tanh_a`` ->
         ``b2news_fac_ExB_tanh_a``).

    Only aliases whose canonical target exists as an explicit ``<switch>``
    in ``b2input.xml`` (and that do not themselves shadow an explicit
    ``<switch>`` entry) are returned.  Returns an empty dict when
    ``b2input.xml`` is absent.
    """
    if not (iter_repo / B2INPUT).is_file():
        return {}
    module = _load_b2mn_module(iter_repo)
    explicit = {
        (sw.findtext("name") or "").strip().lower()
        for sw in module.findall(".//switch")
    }
    explicit.discard("")
    out: dict[str, str] = {}

    def _record(alias: str, target: str) -> None:
        if not alias or alias == target or alias in explicit:
            return
        prev = out.get(alias)
        if prev is not None:
            if prev != target:
                warnings.warn(
                    f"b2input.xml: alias {alias!r} targets both {prev!r} "
                    f"and {target!r}; keeping {prev!r}",
                    stacklevel=3,
                )
            return
        out[alias] = target

    def _resolve_target(raw: str) -> str | None:
        cand = raw.strip().lower()
        if cand != "this" and cand in explicit:
            return cand
        stripped = cand.rstrip(".")
        if stripped != "this" and stripped in explicit:
            return stripped
        return None

    for sw in module.findall(".//switch"):
        target = (sw.findtext("name") or "").strip().lower()
        if not target:
            continue
        desc = _element_text(sw.find("description"))
        if not desc:
            continue
        for m in _ALIAS_FOR_THIS.finditer(desc):
            if _is_alias_token(m.group(2), m.group(1), m.group(3)):
                _record(m.group(2).strip().lower(), target)
        for m in _ALIAS_FOR_NAMED.finditer(desc):
            if not _is_alias_token(m.group(2), m.group(1), m.group(3)):
                continue
            tgt = _resolve_target(m.group(5))
            if tgt is not None:
                _record(m.group(2).strip().lower(), tgt)
    for sg in module.findall(".//switchgroup"):
        desc = _element_text(sg.find("description"))
        if not desc:
            continue
        for m in _ALIAS_FOR_NAMED.finditer(desc):
            if not _is_alias_token(m.group(2), m.group(1), m.group(3)):
                continue
            tgt = _resolve_target(m.group(5))
            if tgt is not None:
                _record(m.group(2).strip().lower(), tgt)
    return out


def inventory(iter_repo: Path, progress=None) -> dict[str, Any]:
    """The switches.json payload: full b2mn.dat switch inventory.

    *progress*, when given, is a display object: it learns the entry
    total once the universe is known (census + defaults + aliases +
    prohibited union), then ticks once per switch entry assembled.
    """
    reads = census_reads(iter_repo)
    docs = documented_defaults(iter_repo)
    group_pats = documented_switchgroup_patterns(iter_repo)
    aliases = documented_aliases(iter_repo)
    aliases_of: dict[str, list[str]] = {}
    for alias, target in sorted(aliases.items()):
        aliases_of.setdefault(target, []).append(alias)
    prohib = prohibited_switches(iter_repo)
    switch_pats = {k: v for k, v in docs.items() if is_wildcard_pattern(k)}
    names = sorted(set(reads) | set(docs) | set(aliases) | set(prohib))
    if progress is not None:
        progress.set_total(len(names))
    switches: list[dict[str, Any]] = []
    for name in names:
        if progress is not None:
            progress.tick()
        doc = docs.get(name)
        alias_target: str | None = None
        matched_pattern: str | None = None
        if doc is None and name in aliases:
            alias_target = aliases[name]
            doc = docs[alias_target]
        elif doc is None and not is_wildcard_pattern(name):
            hit = match_wildcard(name, switch_pats)
            if hit is None and name in reads:
                hit = match_wildcard(name, group_pats)
            if hit is not None:
                matched_pattern, doc = hit
        p = prohib.get(name)
        entry: dict[str, Any] = {
            "switch": name,
            "default": doc["default"] if doc else None,
            "type": doc["type"] if doc else None,
            "description": doc["description"] if doc else None,
            "documented": doc is not None,
            "reads": reads.get(name, []),
        }
        if alias_target is not None:
            entry["alias_of"] = alias_target
        if name in aliases_of:
            entry["aliases"] = aliases_of[name]
        if matched_pattern is not None:
            entry["matched_pattern"] = matched_pattern
        if p is not None:
            entry["prohibited"] = True
            entry["prohibited_message"] = p["message"]
            entry["prohibited_site"] = {"file": p["file"], "line": p["line"]}
        switches.append(entry)
    return {
        "schema": SCHEMA,
        "repo": "SOLPS-ITER",
        "sources": {
            "reads": f"ipget[cir] literal-name call census over {B2_SRC}/**",
            "parser": PARSER_CITE,
            "defaults": f"{B2INPUT} (module b2mn.dat)",
            "prohibited": f"ipprhp select-case list in {IPMAIN}",
        },
        "counts": {
            "switches": len(switches),
            "documented": sum(1 for s in switches if s["documented"]),
            "with_reads": sum(1 for s in switches if s["reads"]),
            "read_sites": sum(len(s["reads"]) for s in switches),
            "prohibited": sum(1 for s in switches if s.get("prohibited")),
        },
        "switches": switches,
    }


def write_inventory(inv: dict[str, Any], path: Path) -> None:
    """Deterministic switches.json writer (indent=1, trailing newline)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(inv, fh, indent=1, sort_keys=False)
        fh.write("\n")
