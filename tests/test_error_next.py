"""AC2: an error envelope suggests the next call (``next: [{tool, args_patch, why}]``).

``engineering.errors.next_calls`` is a pure table: a stale revision names the
refused tool again with the revision it now holds (or a dry run when the
refusal names changed preconditions), a missing handle names ``entity_list``,
a switched document ``document_list``, an absent AutoCAD ``system_launch`` and
a busy or lost one ``system_status``. The server attaches the list to the
structured content only - the text content is untouched - and drops any
suggestion this client could not call.
"""

from __future__ import annotations

import pytest
import pytest_asyncio
from fastmcp import Client

import config
import server
from engineering import errors

LINE = {"x1": 0, "y1": 0, "x2": 10, "y2": 0}


@pytest_asyncio.fixture
async def client(monkeypatch):
    monkeypatch.setenv("AUTOCAD_MCP_BACKEND", "ezdxf")
    async with Client(server.mcp) as connected:
        status = (await connected.call_tool("system_status", {})).structured_content or {}
        assert status.get("backend") == "ezdxf", "these tests must never touch live AutoCAD"
        await connected.call_tool("drawing_new", {})
        yield connected


# ── the table ───────────────────────────────────────────────────────────────


def test_a_stale_revision_retries_the_same_tool_at_the_actual_revision():
    got = errors.next_calls(
        "stale_revision",
        {"actual_revision": 7},
        "entity_move",
        {"handles": ["A"], "dx": 1, "expected_revision": 5},
    )
    assert len(got) == 1
    (row,) = got
    assert row["tool"] == "entity_move"
    assert row["args_patch"] == {"expected_revision": 7}
    assert isinstance(row["why"], str) and row["why"].strip()
    assert set(row) == {"tool", "args_patch", "why"}


def test_a_stale_revision_naming_changed_preconditions_asks_for_a_dry_run():
    fields = {
        "expected_revision": 5,
        "actual_revision": 7,
        "changed": [{"handle": "A", "expected": "x", "actual": "y"}],
    }
    (row,) = errors.next_calls("stale_revision", fields, "cad_batch", {"steps": []})
    assert row["tool"] == "cad_batch"
    assert row["args_patch"] == {"dry_run": True}
    assert row["why"]


@pytest.mark.parametrize(
    "kind, tool",
    [
        ("unknown_handle", "entity_list"),
        ("not_found", "entity_list"),
        ("active_document_changed", "document_list"),
        ("cad_not_running", "system_launch"),
        ("application_busy", "system_status"),
        ("cad_connection_lost", "system_status"),
    ],
)
def test_each_kind_names_its_read_tool(kind, tool):
    got = errors.next_calls(kind, {}, "entity_move", {"handles": ["A"]})
    assert got and got[0]["tool"] == tool
    assert isinstance(got[0]["args_patch"], dict)
    assert got[0]["why"]


@pytest.mark.parametrize("kind", ["policy_refused", "invalid_args", "internal", "no_such_kind"])
def test_a_kind_without_an_entry_suggests_nothing(kind):
    assert errors.next_calls(kind, {"alternatives": [{"tool": "x"}]}, "entity_move", {}) == []


def test_every_suggestion_is_a_cheap_read_or_the_refused_tool_patched():
    fields = {"actual_revision": 3, "changed": [{"handle": "A"}]}
    for kind in errors.ERROR_KINDS:
        for variant in (fields, {"actual_revision": 3}, {}):
            for row in errors.next_calls(kind, dict(variant), "entity_move", {"dx": 1}):
                if row["tool"] == "entity_move":
                    assert set(row["args_patch"]) <= {"expected_revision", "dry_run"}, row
                    assert row["args_patch"], row
                    continue
                card = server._tool_card(row["tool"])
                assert card is not None, f"{kind}: {row['tool']} is not registered"
                assert card.get("cost") in {"read", "safe"}, (kind, row["tool"], card)


# ── through the server ──────────────────────────────────────────────────────


async def _stale_batch(client, via_proxy: bool = False):
    steps = [{"tool": "entity_create_line", "args": LINE}]
    dry = await client.call_tool("cad_batch", {"steps": steps, "dry_run": True})
    revision = dry.structured_content["preview"]["revision"]
    await client.call_tool("entity_create_line", {"x1": 0, "y1": 5, "x2": 10, "y2": 5})
    args = {"steps": steps, "expected_revision": revision}
    if via_proxy:
        return await client.call_tool(
            "call_tool", {"name": "cad_batch", "arguments": args}, raise_on_error=False
        )
    return await client.call_tool("cad_batch", args, raise_on_error=False)


@pytest.mark.asyncio
async def test_a_stale_batch_apply_suggests_its_actual_revision(client):
    result = await _stale_batch(client)
    assert result.is_error is True
    payload = result.structured_content
    assert payload["kind"] == "stale_revision"
    (first, *_) = payload["next"]
    assert first["tool"] == "cad_batch"
    assert first["args_patch"]["expected_revision"] == payload["actual_revision"]
    # The text content is the sentence it always was: no suggestion in the prose.
    text = result.content[0].text
    assert text == payload["message"] == payload["error"]
    assert "next" not in text and "args_patch" not in text


@pytest.mark.asyncio
async def test_a_proxied_call_suggests_the_target_tool_not_call_tool(client):
    result = await _stale_batch(client, via_proxy=True)
    assert result.is_error is True
    payload = result.structured_content
    assert payload["kind"] == "stale_revision"
    assert payload["next"][0]["tool"] == "cad_batch"
    assert payload["next"][0]["args_patch"]["expected_revision"] == payload["actual_revision"]


@pytest.mark.asyncio
async def test_a_missing_handle_suggests_entity_list(client):
    result = await client.call_tool(
        "entity_delete_many", {"handles": ["FFFFFF"]}, raise_on_error=False
    )
    payload = result.structured_content
    assert payload["kind"] == "unknown_handle"
    assert [row["tool"] for row in payload["next"]] == ["entity_list"]


@pytest.mark.asyncio
async def test_a_suggestion_the_policy_refuses_is_dropped(client, monkeypatch):
    monkeypatch.setattr(config.settings, "tool_denylist", ("entity_list",))
    result = await client.call_tool(
        "entity_delete_many", {"handles": ["FFFFFF"]}, raise_on_error=False
    )
    payload = result.structured_content
    assert payload["kind"] == "unknown_handle"
    assert "next" not in payload or payload["next"] == []
    assert all(row["tool"] != "entity_list" for row in payload.get("next", []))


@pytest.mark.asyncio
async def test_a_kind_without_an_entry_carries_no_next(client):
    result = await client.call_tool("entity_create_line", {**LINE, "x1": "a"}, raise_on_error=False)
    payload = result.structured_content
    assert payload["kind"] == "invalid_args"
    assert "next" not in payload
