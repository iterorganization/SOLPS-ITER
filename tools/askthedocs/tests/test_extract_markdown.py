"""Markdown fenced code block extraction tests."""
from __future__ import annotations

from pathlib import Path

from askthedocs import extract


def test_md_fenced_comments_do_not_split_sections_and_code_stays_verbatim(
    tmp_path: Path,
) -> None:
    doc = tmp_path / "tutorial.md"
    doc.write_text(
        "# Setup\n"
        "\n"
        "Intro with **bold** and <span class='icon'>x</span>.\n"
        "\n"
        "```bash\n"
        "# shell comment inside backtick fence\n"
        "echo <dir> && a * b * c\n"
        "> redirected output\n"
        "```\n"
        "\n"
        "~~~python\n"
        "## comment inside tilde fence\n"
        "x = a < b and c * d * e\n"
        "~~~\n"
        "\n"
        "Prose after fences stays under Setup.\n"
        "\n"
        "## Next Step\n"
        "\n"
        "Real subsection prose.\n",
        encoding="utf-8",
    )

    chunks = extract.extract_md("SOLPS-Tutorials", "tutorial.md", doc, "tutorials")
    sections = [c.section for c in chunks]
    assert "shell comment inside backtick fence" not in sections
    assert "comment inside tilde fence" not in sections
    assert sections[:-1] == ["Setup"] * (len(sections) - 1)
    assert sections[-1] == "Setup > Next Step"

    joined = "\n".join(c.text for c in chunks)
    assert "# shell comment inside backtick fence" in joined
    assert "echo <dir> && a * b * c" in joined
    assert "> redirected output" in joined
    assert "x = a < b and c * d * e" in joined
    assert "<span" not in joined
    assert "Intro with bold and x." in joined
