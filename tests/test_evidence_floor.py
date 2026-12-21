"""AC5 - ``EVIDENCE_FLOOR``: on the live engine, only tools with live evidence run.

``EVIDENCE_FLOOR=live`` with the COM engine hides and refuses every tool whose
``discovery/evidence.json`` state is not ``pass`` (``policy_refused``, its
``reason`` the evidence state), except the discovery proxies and the three
system readers. On the headless engine the floor is inactive: nothing is
refused, and ``system_status.policy`` says so.
"""

from __future__ import annotations

import pytest
import pytest_asyncio
from fastmcp import Client

import config
import policy
import server
from discovery.evidence import load_evidence
from policy import PolicyRefusedError


@pytest_asyncio.fixture(autouse=True)
async def _restore(monkeypatch):
    yield
    monkeypatch.undo()
    policy.set_engine(None)
    server._apply_discovery_mode("off")
    await server._apply_tool_profile("full")


def _state_of(state: str) -> str:
    tools = load_evidence()["tools"]
    return next(name for name, row in sorted(tools.items()) if row["live"] == state)


def _cost(name: str) -> str | None:
    card = server._tool_card(name)
    return None if card is None else card.get("cost")


# ── parsing ───────────────────────────────────────────────────────────────


def test_parse_evidence_floor():
    assert config.parse_evidence_floor(None) == "off"
    assert config.parse_evidence_floor("") == "off"
    assert config.parse_evidence_floor("LIVE") == "live"
    assert config.parse_evidence_floor(" off ") == "off"
    with pytest.raises(ValueError) as caught:
        config.parse_evidence_floor("strict")
    assert "off" in str(caught.value) and "live" in str(caught.value)
    assert "strict" in str(caught.value)


def test_an_unknown_floor_stops_startup(monkeypatch):
    monkeypatch.setenv("EVIDENCE_FLOOR", "strict")
    with pytest.raises(ValueError, match="EVIDENCE_FLOOR"):
        config.Settings()


def test_the_setting_reads_the_environment(monkeypatch):
    monkeypatch.delenv("EVIDENCE_FLOOR", raising=False)
    assert config.settings.evidence_floor == "off"
    monkeypatch.setenv("EVIDENCE_FLOOR", "Live")
    assert config.settings.evidence_floor == "live"


# ── the rule ──────────────────────────────────────────────────────────────


def test_live_floor_on_com_refuses_what_lacks_a_pass(monkeypatch):
    monkeypatch.setenv("EVIDENCE_FLOOR", "live")
    policy.set_engine("com")
    assert policy.floor_active()
    assert load_evidence()["tools"]["nest_parts"]["live"] == "unmeasured"

    refused = policy.refusal("nest_parts", "mutate")
    assert isinstance(refused, PolicyRefusedError)
    assert refused.fields()["reason"] == "unmeasured"
    assert refused.fields()["policy"] == "evidence_floor"
    assert refused.kind == "policy_refused"

    partial = _state_of("partial")
    refused = policy.refusal(partial, _cost(partial))
    assert isinstance(refused, PolicyRefusedError)
    assert refused.fields()["reason"] == "partial"

    assert load_evidence()["tools"]["pid_symbol_insert"]["live"] == "pass"
    assert policy.refusal("pid_symbol_insert", "mutate") is None

    for name in (
        "system_status",
        "system_about",
        "system_capabilities",
        "search_tools",
        "call_tool",
        "describe_tool",
    ):
        assert policy.refusal(name, _cost(name) or "read") is None, name


def test_live_floor_on_ezdxf_refuses_nothing(monkeypatch):
    monkeypatch.setenv("EVIDENCE_FLOOR", "live")
    policy.set_engine("ezdxf")
    assert not policy.floor_active()
    assert policy.refusal("nest_parts", "mutate") is None
    partial = _state_of("partial")
    assert policy.refusal(partial, _cost(partial)) is None


def test_the_floor_off_refuses_nothing_on_com(monkeypatch):
    monkeypatch.delenv("EVIDENCE_FLOOR", raising=False)
    policy.set_engine("com")
    assert not policy.floor_active()
    assert policy.refusal("nest_parts", "mutate") is None


def test_describe_reports_the_floor(monkeypatch):
    monkeypatch.setenv("EVIDENCE_FLOOR", "live")
    policy.set_engine("com")
    out = policy.describe()
    assert out["evidence_floor"] == "live"
    assert out["evidence_floor_active"] is True
    policy.set_engine("ezdxf")
    assert policy.describe()["evidence_floor_active"] is False


# ── through the server ────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_tools_list_omits_unmeasured_tools_under_the_floor(monkeypatch, full_catalog):
    async with Client(server.mcp) as client:
        monkeypatch.setenv("EVIDENCE_FLOOR", "live")
        # As the lifespan does on a live seat: the engine first, then the profile.
        policy.set_engine("com")
        await server._apply_tool_profile("full")
        names = {tool.name for tool in await client.list_tools()}
        assert "nest_parts" not in names
        assert "pid_symbol_insert" in names
        assert {"system_status", "system_about", "system_capabilities"} <= names

        result = await client.call_tool("nest_parts", {}, raise_on_error=False)
        assert result.is_error
        payload = result.structured_content or {}
        assert payload.get("kind") == "policy_refused"
        assert payload.get("reason") == "unmeasured"


@pytest.mark.asyncio
async def test_lifespan_sets_the_engine_before_the_profile(monkeypatch, full_catalog):
    monkeypatch.setenv("EVIDENCE_FLOOR", "live")
    monkeypatch.setenv("AUTOCAD_MCP_BACKEND", "ezdxf")
    policy.set_engine("com")  # a stale engine the lifespan must replace
    async with Client(server.mcp) as client:
        assert policy.engine() == "ezdxf"
        names = {tool.name for tool in await client.list_tools()}
        assert "nest_parts" in names
        status = (await client.call_tool("system_status", {})).structured_content
        assert status["policy"]["evidence_floor"] == "live"
        assert status["policy"]["evidence_floor_active"] is False
