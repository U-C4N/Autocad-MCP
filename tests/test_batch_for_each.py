"""``cad_batch`` ``for_each`` (AC1): one step run once per element of a list.

Two forms. A LITERAL list (``"for_each": [h1, h2]``) expands at plan time into
one step per element, so the step ceiling, the tool policy, the literal-handle
pre-check and the dry-run preview all see every expanded step. A ``$ref``
(``"for_each": "$sel.result"``) resolves when its step runs: a value that is
not a list, or an expansion past ``MAX_BATCH_STEPS``, is a run-time step error
``invalid_args`` that the atomic default rolls back. ``$<as>`` and
``$<as>_index`` resolve inside the step's args (whole-string references keep
their type), and the step's ``bind`` receives the list of results.
"""

from __future__ import annotations

import pytest
import pytest_asyncio
from fastmcp import Client

import server

pytestmark = pytest.mark.asyncio

CENTRES = ((10.0, 20.0), (30.0, 40.0), (50.0, 60.0))


@pytest_asyncio.fixture
async def client(monkeypatch):
    monkeypatch.setenv("AUTOCAD_MCP_BACKEND", "ezdxf")
    async with Client(server.mcp) as connected:
        status = (await connected.call_tool("system_status", {})).structured_content or {}
        assert status.get("backend") == "ezdxf", "these tests must never touch live AutoCAD"
        await connected.call_tool("drawing_new", {})
        yield connected


async def _circles(client) -> list[str]:
    handles = []
    for cx, cy in CENTRES:
        made = await client.call_tool(
            "entity_create_circle", {"cx": cx, "cy": cy, "radius": 2.0, "layer": "C"}
        )
        handles.append(made.structured_content["handle"])
    return handles


async def _entities(client, **filters) -> list[dict]:
    result = await client.call_tool("entity_list", {"limit": 1000, **filters})
    return result.structured_content["result"]


async def _points(client) -> list[tuple[float, float]]:
    rows = await _entities(client, type_filter="POINT")
    return sorted(tuple(row["properties"]["bounding_box"]["min"]) for row in rows)


async def _batch(client, steps, **kwargs):
    return await client.call_tool("cad_batch", {"steps": steps, **kwargs}, raise_on_error=False)


def _select_circles() -> dict:
    return {
        "tool": "entity_list",
        "args": {"layer_filter": "C", "type_filter": "CIRCLE"},
        "bind": "sel",
    }


def _mark_centres(**extra) -> dict:
    return {
        "tool": "entity_create_point",
        "for_each": "$sel.result",
        "as": "c",
        "args": {"x": "$c.properties.center.0", "y": "$c.properties.center.1"},
        **extra,
    }


async def test_a_ref_for_each_marks_every_centre_and_binds_the_results(client):
    await _circles(client)
    result = await _batch(
        client,
        [
            _select_circles(),
            _mark_centres(bind="marks"),
            # `marks` is the list of the three results: its third is a POINT.
            {"tool": "entity_get", "args": {"handle": "$marks.2.handle"}, "bind": "third"},
        ],
    )
    payload = result.structured_content
    assert not result.is_error, payload
    assert payload["ok"] is True, payload
    rows = [row for row in payload["results"] if row["i"] == 1]
    assert [row["item"] for row in rows] == [0, 1, 2]
    assert all(row["status"] == "ok" and row["bind"] == "marks" for row in rows)
    assert "marks" in payload["bindings"]
    third = [row for row in payload["results"] if row["i"] == 2][0]
    assert third["status"] == "ok"
    assert await _points(client) == sorted(CENTRES)


async def test_the_index_resolves_to_an_int_per_element(client):
    await _circles(client)
    result = await _batch(
        client,
        [
            _select_circles(),
            {
                "tool": "entity_create_point",
                "for_each": "$sel.result",
                "as": "c",
                "args": {"x": "$c_index", "y": 0},
            },
        ],
    )
    assert result.structured_content["ok"] is True, result.structured_content
    assert await _points(client) == [(0.0, 0.0), (1.0, 0.0), (2.0, 0.0)]


async def test_a_literal_list_is_prechecked_before_anything_runs(client):
    h1, h2, _h3 = await _circles(client)
    before = (await client.call_tool("drawing_info", {})).structured_content["revision"]
    step = {
        "tool": "entity_set_properties",
        "for_each": [h1, h2, "FFFFF"],
        "args": {"handle": "$item", "color": 1},
    }
    result = await _batch(client, [step])
    assert result.is_error
    assert result.structured_content["kind"] == "unknown_handle"
    assert "FFFFF" in result.structured_content["message"]
    after = (await client.call_tool("drawing_info", {})).structured_content["revision"]
    assert after == before, "nothing ran"
    assert all(row["color"] == 256 for row in await _entities(client, layer_filter="C"))

    step["for_each"] = [h1, h2]
    dry = await _batch(client, [step], dry_run=True)
    payload = dry.structured_content
    assert payload["ok"] is True, payload
    planned = payload["preview"]["planned"]
    assert [(row["tool"], row["args"]["handle"]) for row in planned] == [
        ("entity_set_properties", h1),
        ("entity_set_properties", h2),
    ]
    assert [row.get("item") for row in payload["results"]] == [0, 1]


async def test_a_literal_list_past_the_ceiling_is_refused_before_anything_runs(client):
    count = server.MAX_BATCH_STEPS
    result = await _batch(
        client,
        [
            {"tool": "entity_create_point", "args": {"x": 0, "y": 0}},
            {
                "tool": "entity_create_point",
                "for_each": list(range(count)),
                "args": {"x": "$item", "y": 1},
            },
        ],
    )
    assert result.is_error
    assert result.structured_content["kind"] == "invalid_args"
    assert str(count) in result.structured_content["message"]
    assert await _points(client) == []


async def test_a_ref_to_a_dict_is_a_step_error_and_the_default_rolls_back(client):
    await _circles(client)
    result = await _batch(
        client,
        [
            {"tool": "entity_create_point", "args": {"x": 5, "y": 5}},
            _select_circles(),
            {
                "tool": "entity_create_point",
                "for_each": "$sel.result.0.properties",
                "args": {"x": 1, "y": 1},
            },
        ],
    )
    payload = result.structured_content
    assert payload["ok"] is False
    failed = [row for row in payload["results"] if row["status"] == "error"]
    assert failed and failed[0]["error"]["kind"] == "invalid_args"
    assert payload["atomicity"]["rolled_back"] is True
    assert await _points(client) == [], "the earlier point was rolled back"


async def test_an_as_that_shadows_a_binding_is_refused_before_anything_runs(client):
    await _circles(client)
    result = await _batch(
        client,
        [
            {"tool": "entity_create_point", "args": {"x": 5, "y": 5}},
            _select_circles(),
            {
                "tool": "entity_create_point",
                "for_each": "$sel.result",
                "as": "sel",
                "args": {"x": "$sel_index", "y": 0},
            },
        ],
    )
    assert result.is_error
    assert result.structured_content["kind"] == "invalid_args"
    assert "sel" in result.structured_content["message"]
    assert await _points(client) == []


async def test_a_literal_element_whose_reference_fails_rebinds_a_reused_name(client):
    # Stage-2 review finding: an element whose reference cannot resolve at run
    # time starts its step's bind list afresh, as a successful element does,
    # and never appends to what an earlier step bound under the same name.
    result = await _batch(
        client,
        [
            {
                "tool": "entity_create_line",
                "args": {"x1": 0, "y1": 0, "x2": 10, "y2": 0},
                "bind": "r",
            },
            {
                "tool": "block_insert",
                "args": {"name": "NO_SUCH_BLOCK", "x": 0, "y": 0},
                "bind": "b",
            },
            {
                "tool": "entity_create_point",
                "for_each": [1, 2],
                "args": {"x": "$item", "y": "$b.properties.insertion.1"},
                "bind": "r",
            },
            # `r` is now the element list [None, None], not the line's result.
            {"tool": "entity_get", "args": {"handle": "$r.handle"}},
        ],
        on_error="continue",
    )
    payload = result.structured_content
    assert not result.is_error, payload
    assert payload["ok"] is False
    rows = payload["results"]
    assert [row["status"] for row in rows] == ["ok", "error", "error", "error", "error"], rows
    assert [row.get("item") for row in rows[2:4]] == [0, 1]
    assert [row["error"]["kind"] for row in rows[2:]] == ["unresolved_ref"] * 3
    assert "r" in payload["bindings"]
    lines = await _entities(client, type_filter="LINE")
    assert len(lines) == 1, "on_error='continue' keeps the line"
