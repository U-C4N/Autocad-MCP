"""The documents of the 2026-12-21 round (stage 1 and stage 2) say what shipped.

Stage 1: `autocad-mcp doctor` / `autocad-mcp try`, `CAD_SEAT`, the four new
error kinds, the LISP default that refuses everything outside the read tier,
and the issues it closed. Stage 2: the nine ideas (`for_each`, `next`,
`trace`, evidence badges, `EVIDENCE_FLOOR`, the mutation table, the clause
matrix, `lift_to_model`, `markup_ingest`) and the README's counts, which are
derived here from the tree rather than typed.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


#: The README is the front page; its reference sections live in these.
README_PAGES = (
    "README.md",
    "docs/configuration.md",
    "docs/limits.md",
    "docs/tools.md",
    "docs/whats-new.md",
)


@pytest.fixture(scope="module")
def readme() -> str:
    """The README and the pages it links for the detail, as one text."""
    front = _read("README.md")
    for page in README_PAGES[1:]:
        assert f"/{page})" in front or f"/{page}#" in front, f"README.md does not link {page}"
    return "\n".join(_read(page) for page in README_PAGES)


@pytest.fixture(scope="module")
def claude_md() -> str:
    return _read("CLAUDE.md")


@pytest.fixture(scope="module")
def unreleased() -> str:
    text = _read("CHANGELOG.md")
    start = text.index("## [1.9.0]")
    end = text.index("\n## [", start + 1)
    return text[start:end]


# ── stage 1 ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "needle",
    [
        "autocad-mcp doctor",
        "autocad-mcp try",
        "CAD_SEAT",
        "cad_connection_lost",
        "lisp_runtime_error",
        "lisp_not_executed",
        "seat_shared",
    ],
)
def test_readme_names_the_stage_1_surface(readme, needle):
    assert needle in readme


@pytest.mark.parametrize(
    "needle", ["autocad-mcp doctor", "CAD_SEAT", "seat_shared", "cad_connection_lost"]
)
def test_claude_md_names_the_stage_1_surface(claude_md, needle):
    assert needle in claude_md


@pytest.mark.parametrize("issue", ["#23", "#35", "#27", "#28", "#22", "#24", "#25", "#36"])
def test_unreleased_names_every_fixed_issue(unreleased, issue):
    assert re.search(re.escape(issue) + r"\b", unreleased), issue


@pytest.mark.parametrize("pr", ["PR #26", "PR #29", "PR #21"])
def test_unreleased_credits_the_pull_requests(unreleased, pr):
    assert pr in unreleased


def test_the_canonical_skill_mentions_the_doctor():
    assert "autocad-mcp doctor" in _read(".claude/skills/autocad-mcp-premium/SKILL.md")


def _tool_docstring(name: str) -> str:
    tree = ast.parse(_read("server.py"))
    for node in ast.walk(tree):
        if isinstance(node, ast.AsyncFunctionDef) and node.name == name:
            return " ".join((ast.get_docstring(node) or "").split())
    raise AssertionError(f"{name} not found in server.py")


def test_run_lisp_description_no_longer_describes_the_fallthrough():
    doc = _tool_docstring("system_run_lisp")
    assert "goes to the 1.7 symbol denylist" not in doc
    assert not re.search(r"(sends|goes) (the rest|everything else)? ?to the 1\.7", doc)
    assert "outside_read_tier" in doc


def test_security_and_config_texts_follow_the_new_lisp_rule():
    for relative in ("security.py", "config.py"):
        text = " ".join(_read(relative).split())
        assert "sends everything else to the 1.7 denylist" not in text, relative
        assert "sends the rest to the 1.7 denylist" not in text, relative


def test_readme_lisp_texts_follow_the_new_rule(readme):
    assert "sends everything else to the same denylist" not in readme
    assert "sends the rest to the 1.7 denylist" not in readme
    row = next(line for line in readme.splitlines() if line.startswith("| `LISP_POLICY`"))
    assert "refused" in row and "1.7 behaviour" in row


# ── stage 2 ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "needle",
    [
        "lift_to_model",
        "markup_ingest",
        "EVIDENCE_FLOOR",
        "for_each",
        "trace=True",
        "mutation-catch.json",
        "standards-clause-coverage.md",
        "Diagnose your setup",
        "autocad-mcp try flange",
        "--redact",
        "--live",
        "--json",
    ],
)
def test_readme_names_the_stage_2_surface(readme, needle):
    assert needle in readme


def test_readme_states_the_registered_tool_count(readme):
    inventory = json.loads(_read("docs/tool-inventory.json"))["totals"]["tools"]
    assert inventory == 260
    assert f"{inventory} tools" in readme
    assert not re.search(r"\b258\b", readme), "a stale 258 is still in README.md"


def test_readme_quotes_the_measured_mutation_catch_rate(readme):
    data = json.loads(_read("benchmarks/results/published/mutation-catch.json"))
    assert f"{data['caught']} of {data['seeded']}" in readme


def test_readme_environment_table_lists_the_new_variables(readme):
    rows = [line for line in readme.splitlines() if line.startswith("| `")]
    for name in ("CAD_SEAT", "EVIDENCE_FLOOR"):
        assert any(row.startswith(f"| `{name}`") for row in rows), name


def _corpus_counts() -> tuple[int, int]:
    from discovery.aliases import TOOL_ALIASES

    commands: set[str] = set()
    phrases: set[str] = set()
    for record in TOOL_ALIASES.values():
        commands.update(record.acad)
        phrases.update(record.synonyms)
    return len(commands), len(phrases)


def test_readme_alias_counts_equal_the_corpus(readme):
    commands, phrases = _corpus_counts()
    found = re.findall(
        r"([\d,]+) AutoCAD command names and ([\d,]+) distinct synonym phrases", readme
    )
    assert found, "the corpus sentence moved"
    for c, p in found:
        assert int(c.replace(",", "")) == commands
        assert int(p.replace(",", "")) == phrases


def test_system_status_has_a_doctor_synonym():
    from discovery.aliases import TOOL_ALIASES

    assert "doctor" in TOOL_ALIASES["system_status"].synonyms


@pytest.mark.parametrize(
    "needle",
    [
        "for_each",
        "next_calls",
        "trace_issues",
        "load_evidence",
        "EVIDENCE_FLOOR",
        "lift_to_model",
        "markup_ingest",
        'system_status(detail="doctor")',
        "cli.py",
    ],
)
def test_claude_md_names_the_stage_2_mechanisms(claude_md, needle):
    assert needle in claude_md


def test_claude_md_states_no_total_tool_count(claude_md):
    assert not re.search(r"\b2\d\d (registered )?tools\b", claude_md)


@pytest.mark.parametrize(
    "needle",
    [
        "for_each",
        "`next`",
        "trace=True",
        "evidence",
        "EVIDENCE_FLOOR",
        "mutation-catch.json",
        "standards-clause-coverage.md",
        "lift_to_model",
        "markup_ingest",
        "autocad-mcp doctor",
        "autocad-mcp try",
        "CAD_SEAT",
    ],
)
def test_unreleased_names_each_idea(unreleased, needle):
    assert needle in unreleased


def test_unreleased_has_the_three_sections(unreleased):
    for heading in ("### Added", "### Changed", "### Fixed"):
        assert heading in unreleased
