"""Shared tokenizer and parser for Fortran-formatted numeric lines.

Handles standard Python floats (fast path), Fortran D/d exponents,
bare three-digit exponents without E/D (e.g. ``1.2345678-105``), and
abutting fixed-width values with no separating whitespace
(e.g. ``1.0000000E+00-1.2345678-105``).
"""
from __future__ import annotations

import re
from typing import TextIO

# One complete Fortran floating-point token:
# - Decimal mantissa with optional explicit E/D exponent, a bare 2- or
#   3-digit [+-]ddd exponent not followed by another digit, decimal point,
#   or exponent letter, or a bare 1-digit [+-]d exponent only at end of
#   token (so abutting negatives like "1.5-12.5", "1.5-2e+03", or
#   "1.5-1052" split cleanly into two numbers).
# - Integer mantissa with optional explicit E/D exponent (so "12-34" splits
#   as two integers rather than 12e-34).
# - Case-insensitive NaN / Inf / Infinity.
_FORTRAN_NUM_RE = re.compile(
    r"[+-]?(?:"
    r"(?:\d+\.\d*|\.\d+)(?:[eEdD][+-]?\d+|[+-]\d{2,3}(?![\d.eEdD])|[+-]\d(?=$))?"
    r"|\d+(?:[eEdD][+-]?\d+)?"
    r"|[nN][aA][nN]|[iI][nN][fF](?:[iI][nN][iI][tT][yY])?"
    r")"
)
_BARE_EXP_RE = re.compile(r"(?<=\d|\.)([+-]\d+)$")


class LineCounter:
    """Thin wrapper around a text stream tracking the 1-based line number."""

    def __init__(self, fh: TextIO) -> None:
        self._fh = fh
        self.lineno = 0

    def readline(self) -> str:
        line = self._fh.readline()
        if line:
            self.lineno += 1
        return line

    def __iter__(self) -> "LineCounter":
        return self

    def __next__(self) -> str:
        line = self.readline()
        if not line:
            raise StopIteration
        return line

    def __getattr__(self, name: str):
        return getattr(self._fh, name)


def _to_float(token: str) -> float:
    try:
        return float(token)
    except ValueError:
        pass
    if "D" in token or "d" in token:
        return float(token.replace("D", "e").replace("d", "e"))
    fixed = _BARE_EXP_RE.sub(r"e\1", token)
    if fixed != token:
        return float(fixed)
    raise ValueError(f"not a Fortran float: {token!r}")


def _split_word_floats(word: str) -> list[float]:
    """Parse one whitespace-delimited word into one or more Fortran floats."""
    try:
        return [float(word)]
    except ValueError:
        pass
    out: list[float] = []
    pos = 0
    end = len(word)
    while pos < end:
        m = _FORTRAN_NUM_RE.match(word, pos)
        if m is None or m.end() == pos:
            raise ValueError(f"not a Fortran float token: {word!r}")
        out.append(_to_float(m.group(0)))
        pos = m.end()
    return out


def parse_fortran_floats(line: str) -> list[float]:
    """Parse all Fortran floats on *line*; raises ValueError on any bad token."""
    raw = line.split()
    if not raw:
        return []
    try:
        return [float(t) for t in raw]
    except ValueError:
        pass
    out: list[float] = []
    for word in raw:
        out.extend(_split_word_floats(word))
    return out


def parse_fortran_floats_or_label(line: str) -> list[float] | None:
    """Parse a numeric line, distinguish a pure label line, and reject mixed
    corrupted lines.

    Returns:
      - ``[]`` for a blank line.
      - ``list[float]`` when every token on *line* parses as one or more
        Fortran floats.
      - ``None`` when *line* holds NO numeric tokens (a pure label line).
    Raises ``ValueError`` when *line* holds at least one numeric token and at
    least one non-numeric token.
    """
    raw = line.split()
    if not raw:
        return []
    try:
        return [float(t) for t in raw]
    except ValueError:
        pass
    out: list[float] = []
    bad: list[str] = []
    for word in raw:
        try:
            out.extend(_split_word_floats(word))
        except ValueError:
            bad.append(word)
    if not bad:
        return out
    if not out:
        return None
    raise ValueError(f"non-numeric token(s) {bad!r} on numeric line")
