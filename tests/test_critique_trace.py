"""AC3 - a critique finding names the call that drew its culprit (``trace=True``).

``drawing_critique(trace=True)`` adds ``introduced_by`` to every issue that
names handles: the newest durable-journal row whose change summary *added* one
of them (the creating call; later modifications are not recorded), or
``introduced_by: None`` with ``trace_reason: "not_in_journal"``. Without
``trace`` the result is the bare list it always was.
"""

from __future__ import annotations

import pytest
from fastmcp import Client

import server
from engineering.critique_trace import trace_issues

FOCUS = ["property_override"]


def _data(result):
    content = result.structured_content
    if isinstance(content, dict) and set(content) == {"result"}:
        return content["result"]
    return content


async def _call(client, tool, args=None):
    result = await client.call_tool(tool, args or {})
    assert result.is_error is False, result
    return _data(result)


@pytest.fixture
def captured(monkeypatch):
    """The lifespan's backend, so a test can write behind the server's back."""
    holder: dict = {}
    original = server._make_backend

    async def make(*args, **kwargs):
        backend = await original(*args, **kwargs)
        holder["backend"] = backend
        return backend

    monkeypatch.setattr(server, "_make_backend", make)
    return holder


def _by(issues, layer, code):
    found = [
        i for i in issues if i["detail"].get("layer") == layer and i["detail"].get("code") == code
    ]
    assert len(found) == 1, issues
    return found[0]


@pytest.mark.asyncio
async def test_trace_names_the_creating_call_and_admits_what_the_journal_lacks(captured):
    async with Client(server.mcp) as client:
        await _call(client, "drawing_new")
        await _call(client, "drawing_apply_iso_layers", {"standard": "mech"})
        red = await _call(
            client,
            "entity_create_line",
            {"x1": 0, "y1": 0, "x2": 10, "y2": 0, "layer": "GEOMETRY", "color": 1},
        )
        await _call(
            client, "entity_create_line", {"x1": 0, "y1": 5, "x2": 10, "y2": 5, "layer": "GEOMETRY"}
        )
        # Written straight into the document: no journal row added it.
        doc = captured["backend"]._doc
        foreign = doc.modelspace().add_line(
            (0, 20), (10, 20), dxfattribs={"layer": "HIDDEN", "color": 3}
        )
        await _call(client, "checkpoint_create", {"label": "before-review"})

        plain = await _call(client, "drawing_critique", {"focus": FOCUS})
        traced = await _call(client, "drawing_critique", {"focus": FOCUS, "trace": True})
        history = await _call(client, "drawing_history", {"handle": red["handle"]})

    # Default shape unchanged: no trace keys.
    assert isinstance(plain, list) and plain
    assert all("introduced_by" not in i and "trace_reason" not in i for i in plain)

    creating = [r for r in history["rows"] if r["tool"] == "entity_create_line"]
    assert len(creating) == 1, history

    issue = _by(traced, "GEOMETRY", "color_not_bylayer")
    assert issue["handles"] == [red["handle"]]
    culprit = issue["introduced_by"]
    assert culprit["operation_id"] == creating[0]["op"]
    assert culprit["tool"] == "entity_create_line"
    assert culprit["seq"] == creating[0]["seq"]
    assert {"seq", "label", "checkpoint_before"} <= set(culprit)

    orphan = _by(traced, "HIDDEN", "color_not_bylayer")
    assert orphan["handles"] == [foreign.dxf.handle]
    assert orphan["introduced_by"] is None
    assert orphan["trace_reason"] == "not_in_journal"

    # Apart from the trace keys, the traced issues are the plain ones.
    stripped = [
        {k: v for k, v in i.items() if k not in ("introduced_by", "trace_reason")} for i in traced
    ]
    assert stripped == plain


@pytest.mark.asyncio
async def test_trace_issues_picks_the_newest_adding_row_and_skips_issues_without_handles():
    rows = {
        "A1": [
            {
                "seq": 9,
                "operation_id": "op-move",
                "tool": "entity_move",
                "changes_json": '{"added": [], "deleted": []}',
                "args_json": '{"handle": "A1"}',
            },
            {
                "seq": 7,
                "operation_id": "op-new",
                "tool": "entity_create_circle",
                "label": "r2",
                "checkpoint_before": "cp-3",
                "changes_json": '{"added": ["A1"], "deleted": []}',
            },
            {
                "seq": 2,
                "operation_id": "op-old",
                "tool": "entity_create_line",
                "changes_json": '{"added": ["A1"], "deleted": []}',
            },
        ],
    }

    async def history(handle):
        return rows.get(handle.upper(), [])

    issues = [
        {"focus": "x", "handles": ["a1", "B2"], "detail": {}},
        {"focus": "x", "handles": [], "detail": {}},
        {"focus": "x", "handles": [], "detail": {"handles": ["B2"]}},
    ]
    out = await trace_issues(issues, history)
    assert out[0]["introduced_by"] == {
        "operation_id": "op-new",
        "tool": "entity_create_circle",
        "seq": 7,
        "label": "r2",
        "checkpoint_before": "cp-3",
    }
    assert "introduced_by" not in out[1] and "trace_reason" not in out[1]
    assert out[2]["introduced_by"] is None and out[2]["trace_reason"] == "not_in_journal"
    assert "introduced_by" not in issues[0], "the input is not mutated"


@pytest.mark.asyncio
async def test_trace_finds_the_creating_call_behind_more_than_fifty_later_edits():
    # Stage-2 review finding: the reader read only the 50 newest rows naming
    # the handle, so an entity edited 51 times was called not_in_journal.
    async with Client(server.mcp) as client:
        await _call(client, "drawing_new")
        await _call(client, "drawing_apply_iso_layers", {"standard": "mech"})
        red = await _call(
            client,
            "entity_create_line",
            {"x1": 0, "y1": 0, "x2": 10, "y2": 0, "layer": "GEOMETRY", "color": 1},
        )
        for _ in range(51):
            await _call(client, "entity_move", {"handle": red["handle"], "dx": 1, "dy": 0})
        traced = await _call(client, "drawing_critique", {"focus": FOCUS, "trace": True})

    issue = _by(traced, "GEOMETRY", "color_not_bylayer")
    assert issue["handles"] == [red["handle"]]
    assert "trace_reason" not in issue, issue
    assert issue["introduced_by"]["tool"] == "entity_create_line"
