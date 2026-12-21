"""lift_to_model (AC8): foreign geometry lifted into the plan and P&ID models.

Called the way a client calls it, through ``fastmcp.Client(server.mcp)`` on a
fresh headless document. Lifting never moves geometry: every handle and every
coordinate is read back with ``entity_get``, and the entity count stands still.
"""

from __future__ import annotations

import pytest
import pytest_asyncio
from fastmcp import Client

import server
from engineering.arch.layers import ARCH_ROLE_LAYER
from engineering.arch.model import APP_ID as ARCH_APP
from engineering.arch.model import Wall, decode, from_payload
from engineering.pid.xdata import APP_NAME as PID_APP

pytestmark = pytest.mark.asyncio

WALL = ARCH_ROLE_LAYER["wall"]

#: A 4000 x 3000 mm room (wall axes) whose walls are 200 mm line pairs: the
#: inner face lines bound 3800 x 2800, the outer ones 4200 x 3200.
ROOM_LINES = {
    "bottom_in": (100.0, 100.0, 3900.0, 100.0),
    "bottom_out": (-100.0, -100.0, 4100.0, -100.0),
    "top_in": (100.0, 2900.0, 3900.0, 2900.0),
    "top_out": (-100.0, 3100.0, 4100.0, 3100.0),
    "left_in": (100.0, 100.0, 100.0, 2900.0),
    "left_out": (-100.0, -100.0, -100.0, 3100.0),
    "right_in": (3900.0, 100.0, 3900.0, 2900.0),
    "right_out": (4100.0, -100.0, 4100.0, 3100.0),
}
PAIRS = [
    ("bottom_in", "bottom_out"),
    ("top_in", "top_out"),
    ("left_in", "left_out"),
    ("right_in", "right_out"),
]
EXPECTED_AXES = {
    ("bottom_in", "bottom_out"): [[0.0, 0.0], [4000.0, 0.0]],
    ("top_in", "top_out"): [[0.0, 3000.0], [4000.0, 3000.0]],
    ("left_in", "left_out"): [[0.0, 0.0], [0.0, 3000.0]],
    ("right_in", "right_out"): [[4000.0, 0.0], [4000.0, 3000.0]],
}
LONE = (6000.0, 0.0, 6000.0, 2000.0)
WIDE_PAIR = ((0.0, 5000.0, 2000.0, 5000.0), (0.0, 5600.0, 2000.0, 5600.0))


@pytest_asyncio.fixture
async def client(monkeypatch):
    """In-memory client on a fresh headless document - never the operator's AutoCAD."""
    monkeypatch.setenv("AUTOCAD_MCP_BACKEND", "ezdxf")
    async with Client(server.mcp) as connected:
        status = (await connected.call_tool("system_status", {})).structured_content or {}
        assert status.get("backend") == "ezdxf", "these tests must never touch live AutoCAD"
        await connected.call_tool("drawing_new", {})
        yield connected


async def call(client, name, args=None) -> dict:
    return (await client.call_tool(name, args or {})).structured_content


async def refused(client, name, args) -> dict:
    result = await client.call_tool(name, args, raise_on_error=False)
    assert result.is_error, result.structured_content
    return result.structured_content


async def line(client, x1, y1, x2, y2) -> str:
    made = await call(
        client, "entity_create_line", {"x1": x1, "y1": y1, "x2": x2, "y2": y2, "layer": "0"}
    )
    return made["handle"]


async def draw_plan(client) -> dict:
    handles = {name: await line(client, *coords) for name, coords in ROOM_LINES.items()}
    handles["lone"] = await line(client, *LONE)
    handles["wide_a"] = await line(client, *WIDE_PAIR[0])
    handles["wide_b"] = await line(client, *WIDE_PAIR[1])
    return handles


async def entity_count(client) -> int:
    listed = await call(client, "entity_list", {"compact": True, "fields": ["handle"]})
    return int(listed["result"]["total"])


async def revision(client) -> int:
    return int((await call(client, "drawing_info"))["revision"])


async def geometry(client, handle) -> tuple[str, list, list]:
    got = await call(client, "entity_get", {"handle": handle})
    props = got["properties"]
    return got["layer"], list(props["start"][:2]), list(props["end"][:2])


async def layer_names(client) -> set[str]:
    listed = await call(client, "layer_list")
    rows = listed["result"] if isinstance(listed, dict) and "result" in listed else listed
    return {row["name"] for row in rows}


def _by_handles(candidates) -> dict[frozenset, dict]:
    return {frozenset(c["handles"]): c for c in candidates}


# -- walls --------------------------------------------------------------------


async def test_the_dry_run_pairs_the_walls_and_names_every_rejected_line(client):
    handles = await draw_plan(client)
    before_rev = await revision(client)
    before_layers = await layer_names(client)

    result = await call(client, "lift_to_model", {"kind": "walls", "dry_run": True})

    assert result["dry_run"] is True
    candidates = _by_handles(result["candidates"])
    assert len(result["candidates"]) == 4
    for pair in PAIRS:
        key = frozenset(handles[name] for name in pair)
        assert key in candidates, pair
        candidate = candidates[key]
        assert candidate["thickness"] == pytest.approx(200.0)
        assert len(candidate["handles"]) == 2
        axis = candidate["axis"]
        assert [[pytest.approx(v, abs=1e-6) for v in p] for p in axis] == EXPECTED_AXES[pair]

    omitted = {row["handle"]: row["reason"] for row in result["omitted"]}
    assert set(omitted) == {handles["lone"], handles["wide_a"], handles["wide_b"]}
    assert all(isinstance(reason, str) and reason for reason in omitted.values())
    assert "600" in omitted[handles["wide_a"]] and "600" in omitted[handles["wide_b"]]
    assert result["lifted"] == []

    # nothing was written: no revision step, no layer, no record, no layer change
    assert await revision(client) == before_rev
    assert await layer_names(client) == before_layers
    assert WALL not in before_layers
    for name in ROOM_LINES:
        xdata = await call(client, "entity_get_xdata", {"handle": handles[name]})
        assert ARCH_APP not in (xdata.get("xdata") or {})
        assert (await geometry(client, handles[name]))[0] == "0"


async def test_the_apply_needs_a_known_material_named_by_the_refusal(client):
    await draw_plan(client)
    missing = await refused(client, "lift_to_model", {"kind": "walls", "dry_run": False})
    assert missing["kind"] == "invalid_args"
    assert "material" in missing["message"]

    unknown = await refused(
        client,
        "lift_to_model",
        {"kind": "walls", "dry_run": False, "material": "unobtainium"},
    )
    assert unknown["kind"] == "invalid_args"
    assert "unobtainium" in unknown["message"] and "brick" in unknown["message"]
    assert WALL not in await layer_names(client)


async def test_the_apply_keeps_every_handle_and_coordinate_and_the_room_reads_at_one(client):
    handles = await draw_plan(client)
    before = {name: await geometry(client, handle) for name, handle in handles.items()}
    count = await entity_count(client)

    result = await call(
        client, "lift_to_model", {"kind": "walls", "dry_run": False, "material": "brick"}
    )

    assert result["dry_run"] is False
    assert len(result["lifted"]) == 4
    assert result["changes"]["added"] == [] and result["changes"]["deleted"] == []
    assert result["changes"]["counts"]["modified"] == 8
    assert await entity_count(client) == count
    assert WALL in await layer_names(client)

    paired = {handles[n] for pair in PAIRS for n in pair}
    for name, handle in handles.items():
        layer, start, end = await geometry(client, handle)
        _, start0, end0 = before[name]
        assert (start, end) == (start0, end0), name
        assert layer == (WALL if handle in paired else "0"), name

    for pair in PAIRS:
        walls = []
        for name in pair:
            raw = await call(
                client, "entity_get_xdata", {"handle": handles[name], "app_name": ARCH_APP}
            )
            wall = from_payload(decode(raw["xdata"][ARCH_APP]))
            assert isinstance(wall, Wall)
            assert wall.thickness == pytest.approx(200.0)
            assert wall.material == "brick"
            walls.append(wall)
        assert walls[0] == walls[1], "both face lines carry the one wall record"
        assert [list(p) for p in walls[0].axis] == [
            [pytest.approx(v, abs=1e-6) for v in p] for p in EXPECTED_AXES[pair]
        ]

    rooms = await call(client, "arch_rooms_detect")
    assert rooms["count"] == 1
    room = rooms["rooms"][0]
    assert room["area"] == pytest.approx(3800.0 * 2800.0, rel=1e-3)
    assert room["confidence"] == 1.0


async def test_an_unknown_kind_is_refused_naming_the_two_kinds(client):
    answer = await refused(client, "lift_to_model", {"kind": "holes"})
    assert answer["kind"] == "invalid_args"
    assert "holes" in answer["message"]
    assert "walls" in answer["message"] and "pid_symbols" in answer["message"]


# -- P&ID symbols ---------------------------------------------------------------


async def test_pid_symbols_tags_a_parsed_tag_and_the_graph_keeps_it_heuristic(client):
    await call(
        client,
        "block_define",
        {
            "name": "SYM_A",
            "entities": [{"type": "circle", "cx": 0, "cy": 0, "r": 5}],
            "attdefs": [{"tag": "TAG", "x": 0, "y": 6, "height": 2.5}],
        },
    )
    good = (
        await call(
            client,
            "block_insert",
            {"name": "SYM_A", "x": 50, "y": 50, "attributes": {"TAG": "FIC-101"}},
        )
    )["handle"]
    bad = (
        await call(
            client,
            "block_insert",
            {"name": "SYM_A", "x": 150, "y": 50, "attributes": {"TAG": "XYZ"}},
        )
    )["handle"]
    count = await entity_count(client)

    dry = await call(client, "lift_to_model", {"kind": "pid_symbols"})
    assert dry["dry_run"] is True
    assert [c["handle"] for c in dry["candidates"]] == [good]
    assert dry["candidates"][0]["tag"] == "FIC-101"
    xdata = await call(client, "entity_get_xdata", {"handle": good})
    assert PID_APP not in (xdata.get("xdata") or {}), "a dry run writes nothing"

    result = await call(client, "lift_to_model", {"kind": "pid_symbols", "dry_run": False})
    assert [row["handle"] for row in result["lifted"]] == [good]
    omitted = {row["handle"]: row["reason"] for row in result["omitted"]}
    assert set(omitted) == {bad}
    assert "XYZ" in omitted[bad] and "format" in omitted[bad], "the parser's own reason"
    assert await entity_count(client) == count

    graph = await call(client, "pid_graph")
    nodes = {node["id"]: node for node in graph["nodes"]}
    node = nodes[good]
    assert node["tag"] == "FIC-101"
    assert node["source"] == "heuristic"
    assert node["confidence"] == 0.6
    assert node["lifted"] is True
    assert not nodes.get(bad, {}).get("lifted")
