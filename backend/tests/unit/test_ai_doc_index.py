"""Guard (WP-17, AT14-04): ``doc/AI_TOOL_CHAIN.md`` is an index of numbered sections.

The 4 500-line log was split into ``doc/ai_toolchain/*.md`` without renumbering, because code
comments and documents cite a section as ``AI_TOOL_CHAIN.md §49``. The index must list every
section exactly where it is, and every citation must name a section that exists.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
INDEX = ROOT / "doc" / "AI_TOOL_CHAIN.md"
FAMILY_DIR = ROOT / "doc" / "ai_toolchain"

_HEADING = re.compile(r"^## (\d+[a-z]?)\. ")
_SUBSECTION = re.compile(r"^### (\d+[a-z])\. ")  # "### 10a." inside §10, cited as §10a
_ROW = re.compile(r"^\| (\d+[a-z]?) \| .* \| `ai_toolchain/([A-Za-z0-9_.-]+)` \|$")
# "AI_TOOL_CHAIN.md §49", "`doc/AI_TOOL_CHAIN.md` §10a", "AI_TOOL_CHAIN §27.2"
_CITATION = re.compile(r"AI_TOOL_CHAIN(?:\.md)?[`'\")\s,:]{0,4}§(\d+[a-z]?)")
# Where citations live (generated and third-party directories are not searched).
SEARCHED = (
    ("backend", {".py", ".md"}),
    ("doc", {".md"}),
    ("frontend/src", {".ts", ".tsx"}),
    ("mcp", {".py", ".md"}),
    ("docker", {".md", ".sh", ".yml"}),
    ("libs", {".py", ".md"}),
    ("agent", {".py", ".md"}),
)
SKIPPED_PARTS = {"node_modules", ".venv", ".next", "__pycache__", "analysis", "plans", ".git"}


def _headings(path: Path) -> list[str]:
    """The numbered sections of a family file; a ``## 1. x`` inside a code fence is not one."""
    found, fenced = [], False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("```"):
            fenced = not fenced
        elif not fenced and (match := _HEADING.match(line)):
            found.append(match.group(1))
    return found


def _lettered_subsections() -> set[str]:
    return {
        match.group(1)
        for path in FAMILY_DIR.glob("*.md")
        for line in path.read_text(encoding="utf-8").splitlines()
        if (match := _SUBSECTION.match(line))
    }


def _index() -> dict[str, str]:
    rows = {}
    for line in INDEX.read_text(encoding="utf-8").splitlines():
        if match := _ROW.match(line):
            assert match.group(1) not in rows, f"§{match.group(1)} is listed twice"
            rows[match.group(1)] = match.group(2)
    return rows


def _files_with_citations() -> list[Path]:
    paths = []
    for directory, suffixes in SEARCHED:
        for path in (ROOT / directory).rglob("*"):
            if path.suffix in suffixes and not SKIPPED_PARTS & set(path.parts) and path.is_file():
                paths.append(path)
    paths.append(ROOT / "CLAUDE.md")
    return paths


def test_the_index_lists_every_section_in_the_file_that_holds_it() -> None:
    held = {
        number: path.name
        for path in sorted(FAMILY_DIR.glob("*.md"))
        if path.name != "REFERENCE.md"
        for number in _headings(path)
    }

    assert _index() == held


def test_no_section_number_is_defined_twice() -> None:
    numbers = [
        number
        for path in FAMILY_DIR.glob("*.md")
        if path.name != "REFERENCE.md"
        for number in _headings(path)
    ]

    assert len(numbers) == len(set(numbers))


def test_every_citation_of_a_section_names_a_section_that_exists() -> None:
    known = set(_index()) | _lettered_subsections()
    missing = {}
    checked = 0
    for path in _files_with_citations():
        if path == INDEX:
            continue
        for number in _CITATION.findall(path.read_text(encoding="utf-8", errors="ignore")):
            checked += 1
            if number not in known:
                missing.setdefault(str(path.relative_to(ROOT)), set()).add(number)

    assert checked > 100  # the pattern still finds the citations
    assert missing == {}


def test_the_index_says_where_to_read() -> None:
    text = INDEX.read_text(encoding="utf-8")

    assert "doc/ai_toolchain/REFERENCE.md" in text and "doc/ai_toolchain/LOG.md" in text
    assert "the section numbers did not change" in text


def test_the_headings_parser_skips_a_numbered_heading_in_a_code_fence(tmp_path: Path) -> None:
    page = tmp_path / "x.md"
    page.write_text("## 1. real\n```\n## 2. in a fence\n```\n## 3a. also real\n", encoding="utf-8")

    assert _headings(page) == ["1", "3a"]


def test_a_citation_is_found_in_each_form_the_code_uses() -> None:
    text = (
        "AI_TOOL_CHAIN.md §49, `doc/AI_TOOL_CHAIN.md` §10a, (AI_TOOL_CHAIN §27.2) "
        'and "AI_TOOL_CHAIN.md": §5'
    )

    assert _CITATION.findall(text) == ["49", "10a", "27", "5"]


def test_a_lettered_subsection_can_be_cited_but_is_not_an_index_row() -> None:
    assert "10a" in _lettered_subsections()
    assert "10a" not in _index()
