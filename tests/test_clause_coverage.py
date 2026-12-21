"""The standards clause matrix (AC7): every row is held to the code it claims.

``docs/standards/clauses.json`` says, per standard, which topics the code
checks automatically (``auto``), draws or refuses without a critique check on a
foreign drawing (``partial``) or leaves to the drafter (``manual``). A row may
only name critique focuses and issue codes the code really emits, test
functions that really exist, and a clause reference only where the repository
itself already cites it - on the very line ``ref_source`` points at.
"""

from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CLAUSES = ROOT / "docs" / "standards" / "clauses.json"
DOC = ROOT / "docs" / "standards-clause-coverage.md"

#: standard -> the number its citations carry.
STANDARD_NUMBER = {
    "ISO 5457": "5457",
    "ISO 128": "128",
    "ISO 129": "129",
    "ISO 7200": "7200",
    "ISO 1101": "1101",
    "ISA-5.1": "5.1",
}
STATUSES = {"auto", "partial", "manual"}
FIELDS = {"standard", "ref", "ref_source", "topic", "status", "checks", "tests"}


def _rows() -> list[dict]:
    data = json.loads(CLAUSES.read_text(encoding="utf-8"))
    rows = data["rows"] if isinstance(data, dict) else data
    assert rows, "the matrix is empty"
    return rows


@lru_cache(maxsize=1)
def _engineering_literals() -> frozenset[str]:
    found: set[str] = set()
    for path in (ROOT / "engineering").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                found.add(node.value)
    return frozenset(found)


@lru_cache(maxsize=None)
def _test_functions(rel: str) -> frozenset[str]:
    tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
    return frozenset(
        n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    )


def _row_id(row: dict) -> str:
    return f"{row.get('standard')} / {row.get('topic')}"


def test_every_row_has_the_schema_and_a_closed_standard_and_status():
    for row in _rows():
        assert set(row) == FIELDS, _row_id(row)
        assert row["standard"] in STANDARD_NUMBER, _row_id(row)
        assert row["status"] in STATUSES, _row_id(row)
        assert isinstance(row["topic"], str) and 0 < len(row["topic"]) <= 120, _row_id(row)
        assert isinstance(row["checks"], list) and isinstance(row["tests"], list)
        assert isinstance(row["ref"], str) and isinstance(row["ref_source"], str)


def test_every_check_is_a_focus_or_an_issue_code_the_code_emits():
    from engineering.critique_catalog import FOCUS_CATALOG

    literals = _engineering_literals()
    for row in _rows():
        for check in row["checks"]:
            assert check in FOCUS_CATALOG or check in literals, (
                f"{_row_id(row)}: {check!r} is neither a focus nor an engineering/ literal"
            )


def test_every_test_entry_names_an_existing_test_function():
    pattern = re.compile(r"^tests/[\w/]+\.py::\w+$")
    for row in _rows():
        for entry in row["tests"]:
            assert pattern.match(entry), f"{_row_id(row)}: malformed {entry!r}"
            rel, func = entry.split("::")
            assert (ROOT / rel).is_file(), f"{_row_id(row)}: no file {rel}"
            assert func in _test_functions(rel), f"{_row_id(row)}: no {func} in {rel}"


def test_a_reference_is_cited_on_the_line_its_source_names():
    excluded = {CLAUSES.resolve(), DOC.resolve()}
    for row in _rows():
        if not row["ref"]:
            assert row["ref_source"] == "", f"{_row_id(row)}: a source without a ref"
            continue
        match = re.match(r"^(.+):(\d+)$", row["ref_source"])
        assert match, f"{_row_id(row)}: ref_source {row['ref_source']!r} is not path:line"
        path = (ROOT / match.group(1)).resolve()
        assert path not in excluded, f"{_row_id(row)}: a ref may not cite the matrix itself"
        assert path.is_file(), f"{_row_id(row)}: no file {match.group(1)}"
        lines = path.read_text(encoding="utf-8").splitlines()
        number = int(match.group(2))
        assert 1 <= number <= len(lines), f"{_row_id(row)}: line {number} out of range"
        line = lines[number - 1]
        assert STANDARD_NUMBER[row["standard"]] in line, f"{_row_id(row)}: {line!r}"
        assert row["ref"] in line, f"{_row_id(row)}: {row['ref']!r} not in {line!r}"


def test_an_auto_row_has_a_test_and_a_check():
    for row in _rows():
        if row["status"] == "auto":
            assert row["tests"] and row["checks"], _row_id(row)


def test_each_standard_has_at_least_three_rows():
    counts = {name: 0 for name in STANDARD_NUMBER}
    for row in _rows():
        counts[row["standard"]] += 1
    assert all(n >= 3 for n in counts.values()), counts


def test_the_generated_document_is_current():
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "build_clause_coverage.py"), "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_the_check_fails_on_drift(tmp_path):
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import build_clause_coverage as gen
    finally:
        sys.path.remove(str(ROOT / "scripts"))
    text = gen.render(_rows())
    assert "| ISO 5457 |" in text or "## ISO 5457" in text
    stale = tmp_path / "coverage.md"
    stale.write_text(text + "\nhand edit\n", encoding="utf-8")
    assert gen.main(["--check", "--out", str(stale)]) == 1
    stale.write_text(text, encoding="utf-8")
    assert gen.main(["--check", "--out", str(stale)]) == 0


@pytest.mark.parametrize("standard", sorted(STANDARD_NUMBER))
def test_the_document_has_a_section_per_standard(standard):
    assert f"## {standard}" in DOC.read_text(encoding="utf-8")
