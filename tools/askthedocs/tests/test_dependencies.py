"""What the package asks for at install time.

pypdf decodes the fonts embedded in a PDF through fontTools whenever
that library is importable, and reads documents otherwise without it
(words cut, signs wrong, sentences split).  So the package brings the
library itself: its reading must not depend on which other packages
share the installation folder."""

from __future__ import annotations

import re
from pathlib import Path

PYPROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"


def _requirements() -> set[str]:
    """The names of the base install's requirements, in lower case."""
    text = PYPROJECT.read_text(encoding="utf-8")
    block = re.search(r"^dependencies = \[(.*?)^]", text, re.S | re.M)
    assert block, "the dependencies block was not found"
    return {match.group(1).lower()
            for match in re.finditer(r'"([A-Za-z0-9._-]+)\s*[<>=!~]',
                                     block.group(1))}


def test_the_pdf_reading_brings_its_font_library() -> None:
    assert "fonttools" in _requirements()


def _fallback_line() -> str:
    """The dependency line of the FTS5 fallback wheel, as it stands."""
    text = PYPROJECT.read_text(encoding="utf-8")
    return next(line for line in text.splitlines()
                if "pysqlite3-binary" in line and not line.lstrip().startswith("#"))


def test_the_fallback_wheel_is_asked_for_only_where_its_wheels_are() -> None:
    """pysqlite3-binary ships wheels up to Python 3.14 and no source
    archive: asked for on 3.15, the whole install stops at resolution.
    So the line carries the ceiling, and on 3.15 the FTS5 probe of the
    package decides, as on every platform the line leaves out."""
    assert "pysqlite3-binary" in _requirements()
    line = _fallback_line().replace('"', "'")
    assert "platform_system == 'Linux'" in line
    assert "platform_machine == 'x86_64'" in line
    assert "python_version < '3.15'" in line
