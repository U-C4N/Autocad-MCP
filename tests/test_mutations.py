"""The critique mutation table (AC6): seeded faults, measured catches.

``benchmarks/mutations.py`` builds one clean reference drawing (a dimensioned
plate on the ISO mech layers and a two-instrument P&ID loop), seeds one fault
per mutation on a fresh copy and runs ``drawing_critique(focus=None)``. These
tests hold the shape of the report, its determinism and its agreement with the
published table - never which mutations are caught, which is what the run
measures.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from benchmarks import mutations

REPO = Path(__file__).resolve().parents[1]
PUBLISHED = REPO / "benchmarks" / "results" / "published" / "mutation-catch.json"

REQUIRED_IDS = {
    "dim_text_override",
    "untrimmed_corner",
    "lineweight_not_bylayer",
    "pid_duplicate_tag",
    "construction_left",
    "duplicate_entity",
}


@pytest.fixture(scope="module")
def two_runs(tmp_path_factory):
    first = mutations.run(tmp_path_factory.mktemp("mutations_a"))
    second = mutations.run(tmp_path_factory.mktemp("mutations_b"))
    return first, second


def test_reference_drawing_critiques_clean(tmp_path):
    path = mutations.reference_drawing(tmp_path)
    assert Path(path).is_file()
    assert mutations.critique_file(path) == []


def test_mutation_catalogue():
    ids = [m.id for m in mutations.MUTATIONS]
    assert len(ids) >= 8
    assert len(ids) == len(set(ids))
    assert REQUIRED_IDS <= set(ids)
    for m in mutations.MUTATIONS:
        assert m.expected_focus, m.id


def test_report_shape_and_rate(two_runs):
    report, _ = two_runs
    rows = report["mutations"]
    assert [r["id"] for r in rows] == [m.id for m in mutations.MUTATIONS]
    for row in rows:
        assert {"id", "expected_focus", "caught_by", "caught"} <= set(row)
        assert isinstance(row["caught_by"], list)
        assert row["caught"] == (row["expected_focus"] in row["caught_by"])
    seeded = sum(cell["seeded"] for cell in report["by_focus"].values())
    caught = sum(cell["caught"] for cell in report["by_focus"].values())
    assert seeded == len(rows)
    assert caught == sum(1 for r in rows if r["caught"])
    for focus, cell in report["by_focus"].items():
        mine = [r for r in rows if r["expected_focus"] == focus]
        assert cell == {"seeded": len(mine), "caught": sum(1 for r in mine if r["caught"])}
    assert report["catch_rate"] == pytest.approx(caught / seeded)


def test_run_is_deterministic(two_runs):
    first, second = two_runs
    assert mutations.comparable(first) == mutations.comparable(second)


def test_run_equals_the_published_table(two_runs):
    report, _ = two_runs
    published = json.loads(PUBLISHED.read_text(encoding="utf-8"))
    assert mutations.comparable(report) == mutations.comparable(published)
    assert "generated_at" in published


def test_check_mode_exits_zero():
    env = dict(os.environ)
    env["AUTOCAD_MCP_BACKEND"] = "ezdxf"
    done = subprocess.run(
        [sys.executable, "-m", "benchmarks.mutations", "--check"],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
