"""#28: drawing_new's engineering bootstrap says which linetype or layer failed.

``ensure_standard_linetypes`` / ``ensure_engineering_layers`` never raise for
one item: they answer ``"failed: <message>"`` in their status maps, and before
#28 ``drawing_new`` reported ``bootstrap.ok: true`` over them.
"""

from __future__ import annotations

import pytest
from fastmcp import Client

import server
from backends.ezdxf_backend import EzdxfBackend


@pytest.mark.asyncio
async def test_a_failed_layer_makes_the_bootstrap_degraded(monkeypatch):
    original = EzdxfBackend.layer_create

    async def failing(self, name, *args, **kwargs):
        if str(name).upper() == "HIDDEN":
            raise RuntimeError("layer table is read-only")
        return await original(self, name, *args, **kwargs)

    monkeypatch.setattr(EzdxfBackend, "layer_create", failing)
    async with Client(server.mcp) as client:
        payload = (await client.call_tool("drawing_new", {})).structured_content
    boot = payload["bootstrap"]
    assert boot["ok"] is False
    assert boot["failed"] == [
        {"kind": "layer", "name": "HIDDEN", "error": "layer table is read-only"}
    ]
    assert payload["status"] == "degraded"
    assert boot["layers"]["HIDDEN"].startswith("failed:")


@pytest.mark.asyncio
async def test_a_failed_linetype_is_listed_too(monkeypatch):
    original = EzdxfBackend.linetype_load

    async def failing(self, name, *args, **kwargs):
        if str(name).upper() == "PHANTOM":
            raise RuntimeError("no such pattern")
        return await original(self, name, *args, **kwargs)

    monkeypatch.setattr(EzdxfBackend, "linetype_load", failing)
    async with Client(server.mcp) as client:
        payload = (await client.call_tool("drawing_new", {})).structured_content
    boot = payload["bootstrap"]
    assert boot["ok"] is False
    assert {"kind": "linetype", "name": "PHANTOM", "error": "no such pattern"} in boot["failed"]
    assert payload["status"] == "degraded"


@pytest.mark.asyncio
async def test_a_clean_bootstrap_keeps_the_old_shape():
    async with Client(server.mcp) as client:
        payload = (await client.call_tool("drawing_new", {})).structured_content
    boot = payload["bootstrap"]
    assert boot["ok"] is True
    assert set(boot) == {"ok", "linetypes", "layers"}
    assert "status" not in payload
