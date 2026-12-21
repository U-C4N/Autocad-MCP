"""Live evidence on the tool cards (AC4).

``scripts/build_evidence.py`` maps every registered tool to its entry points -
the backend methods it calls and the module-level functions it hands the
backend to - and every live smoke to the entry points it reaches the same way
(both read by AST), joins the newest live matrix and writes
``discovery/evidence.json``. ``describe_tool`` and ``docs/tool-inventory.json``
carry the result; the list cards (search hits, pinned cards) do not.
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from pathlib import Path

import pytest
from fastmcp import Client

import server
from discovery import evidence as ev
from scripts import build_evidence as build

ROOT = Path(__file__).resolve().parents[1]
LIVE_STATES = {"pass", "partial", "fail", "unmeasured"}


@pytest.fixture(scope="module")
def registered() -> set[str]:
    return {tool.name for tool in asyncio.run(server._registered_tools())}


@pytest.fixture(scope="module")
def maps():
    """The two AST maps and the newest matrix, recomputed here."""
    matrix_path = build.newest_matrix()
    matrix = json.loads(matrix_path.read_text(encoding="utf-8"))
    return build.tool_entry_points(), build.smoke_entry_points(matrix), matrix


def test_check_mode_accepts_the_committed_file():
    done = subprocess.run(
        [sys.executable, "scripts/build_evidence.py", "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr


def test_check_mode_reports_drift(tmp_path, monkeypatch, capsys):
    stale = tmp_path / "evidence.json"
    stale.write_text('{"tools": {}}\n', encoding="utf-8")
    monkeypatch.setattr(build, "EVIDENCE_PATH", stale)
    assert build.main(["--check"]) == 1
    assert "python scripts/build_evidence.py" in capsys.readouterr().out


def test_every_registered_tool_has_one_live_state(registered):
    tools = ev.load_evidence()["tools"]
    assert set(tools) == registered
    bad = {
        name: row.get("live") for name, row in tools.items() if row.get("live") not in LIVE_STATES
    }
    assert not bad
    assert all(isinstance(row.get("smokes"), list) for row in tools.values())


def test_tools_whose_engineering_entry_point_a_passing_smoke_calls_pass(maps):
    tool_map, smoke_map, matrix = maps
    tools = ev.load_evidence()["tools"]
    passing = {row["smoke"] for row in matrix["rows"] if row["status"] == "pass"}
    for tool, entry, smoke in (
        ("pid_symbol_insert", "engineering.pid.insert.place_symbol", "pid"),
        ("mech_part_draw", "engineering.mech.draw.draw_part", "mech"),
    ):
        assert entry in tool_map[tool], (tool, sorted(tool_map[tool]))
        assert smoke in passing
        assert entry in smoke_map[smoke], (smoke, entry)
        assert tools[tool]["live"] == "pass", (tool, tools[tool])
        assert smoke in tools[tool]["smokes"]


def test_a_tool_added_after_the_live_run_is_unmeasured():
    assert ev.load_evidence()["tools"]["nest_parts"]["live"] == "unmeasured"


def test_a_partial_tool_reaches_some_but_not_all_of_its_entry_points(maps):
    tool_map, smoke_map, matrix = maps
    tools = ev.load_evidence()["tools"]
    partial = sorted(name for name, row in tools.items() if row["live"] == "partial")
    assert partial, "no tool is partial"
    newest = build.newest_rows(matrix)
    reached = set().union(
        *(smoke_map.get(name, set()) for name, row in newest.items() if row["status"] == "pass")
    )
    for name in partial:
        entries = tool_map[name]
        hit = entries & reached
        assert hit and hit != entries, (name, sorted(entries), sorted(hit))


def test_generic_reads_are_not_entry_points_of_a_writing_tool(maps):
    tool_map, _, _ = maps
    costs = build.tool_costs()
    for name, entries in tool_map.items():
        if costs.get(name) != "read":
            assert not entries & build.GENERIC_READS, (name, sorted(entries & build.GENERIC_READS))
    assert "backend.drawing_info" in tool_map["drawing_info"]


def test_the_file_carries_the_matrix_it_was_joined_with(maps):
    _, _, matrix = maps
    data = ev.load_evidence()
    assert data["release"] == matrix["release"]
    assert data["seat"] == matrix["seat"]
    assert data["server_sha"] == matrix["server"]["sha"]


def test_the_file_is_written_with_sorted_keys():
    text = build.EVIDENCE_PATH.read_text(encoding="utf-8")
    data = json.loads(text)
    assert text == json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def test_a_missing_file_makes_every_tool_unmeasured(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "EVIDENCE_PATH", tmp_path / "absent.json")
    ev.load_evidence.cache_clear()
    try:
        data = ev.load_evidence()
        assert data["tools"]["pid_symbol_insert"]["live"] == "unmeasured"
        assert data["tools"].get("anything")["live"] == "unmeasured"
        assert ev.evidence_for("pid_symbol_insert")["live"] == "unmeasured"
    finally:
        ev.load_evidence.cache_clear()


@pytest.mark.asyncio
async def test_describe_tool_card_carries_the_evidence():
    server._apply_discovery_mode("search")
    async with Client(server.mcp) as client:
        card = (
            await client.call_tool("describe_tool", {"name": "pid_symbol_insert"})
        ).structured_content
    assert card["evidence"]["live"] == "pass"
    assert "pid" in card["evidence"]["smokes"]
    assert card["evidence"]["smokes"] == ev.load_evidence()["tools"]["pid_symbol_insert"]["smokes"]


@pytest.mark.asyncio
async def test_list_cards_carry_no_evidence():
    server._apply_discovery_mode("search")
    async with Client(server.mcp) as client:
        listed = await client.list_tools()
        hits = await client.call_tool("search_tools", {"query": "insert a P&ID symbol"})
    for tool in listed:
        dumped = tool.model_dump(mode="json", exclude_none=True)
        assert "evidence" not in dumped
        assert "evidence" not in (dumped.get("meta") or {})
        assert "evidence" not in json.dumps(dumped.get("_meta") or {})
    text = "\n".join(getattr(block, "text", "") for block in hits.content)
    assert "pid_symbol_insert" in text
    assert "evidence" not in text and "unmeasured" not in text


def test_the_inventory_rows_carry_the_evidence():
    inventory = json.loads((ROOT / "docs" / "tool-inventory.json").read_text(encoding="utf-8"))
    tools = ev.load_evidence()["tools"]
    for row in inventory["tools"]:
        assert row["evidence"] == {
            "live": tools[row["name"]]["live"],
            "smokes": tools[row["name"]]["smokes"],
        }, row["name"]
