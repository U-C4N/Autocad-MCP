"""#24: the sign of ``tol_lower`` is stated once and reported back as drawn.

``tol_lower`` is the *magnitude* of the lower deviation (0.1 prints -0.1); a
negative value puts the lower deviation above nominal, which double-positive
ISO 286 fits (p6) need, so it is never refused. What this pins (AC8):

* the three toleranced dimension tools describe ``tol_lower`` with one
  identical sentence naming the magnitude contract;
* in deviation mode each result carries ``tolerance`` with the signed texts the
  renderer draws, and a negative ``tol_lower`` without a ``fit`` warns.
"""

from __future__ import annotations

import pytest
import pytest_asyncio
from fastmcp import Client

import server
from engineering.tolerances import deviation_texts


@pytest_asyncio.fixture
async def client(monkeypatch):
    monkeypatch.setenv("AUTOCAD_MCP_BACKEND", "ezdxf")
    async with Client(server.mcp) as connected:
        status = (await connected.call_tool("system_status", {})).structured_content or {}
        assert status.get("backend") == "ezdxf"
        await connected.call_tool("drawing_new", {})
        yield connected


async def _call(client, tool, args):
    return (await client.call_tool(tool, args)).structured_content


def _linear(**tol):
    return {"x1": 0, "y1": 0, "x2": 50, "y2": 0, "dim_x": 25, "dim_y": -10, **tol}


@pytest.mark.asyncio
async def test_negative_tol_lower_prints_plus_and_warns(client):
    await _call(client, "entity_create_line", {"x1": 0, "y1": 0, "x2": 50, "y2": 0})
    out = await _call(
        client,
        "dimension_linear",
        _linear(tol_mode="deviation", tol_upper=0.3, tol_lower=-0.1),
    )
    tol = out["tolerance"]
    assert tol["mode"] == "deviation"
    assert tol["upper"] == pytest.approx(0.3)
    assert tol["lower"] == pytest.approx(-0.1)
    assert tol["upper_text"].startswith("+")
    assert tol["lower_text"].startswith("+")
    warnings = out.get("warnings") or []
    assert any("tol_lower" in w for w in warnings), warnings
    assert any("pass 0.1 for -0.1" in w for w in warnings), warnings


@pytest.mark.asyncio
async def test_positive_tol_lower_prints_minus_without_warning(client):
    out = await _call(
        client,
        "dimension_linear",
        _linear(tol_mode="deviation", tol_upper=0.3, tol_lower=0.1),
    )
    tol = out["tolerance"]
    assert tol["upper_text"].startswith("+")
    assert tol["lower_text"].startswith("-")
    assert not [w for w in out.get("warnings") or [] if "tol_lower" in w]


@pytest.mark.asyncio
async def test_radius_and_diameter_carry_tolerance(client):
    await _call(client, "entity_create_circle", {"cx": 0, "cy": 0, "radius": 10})
    rad = await _call(
        client,
        "dimension_radius",
        {
            "center_x": 0,
            "center_y": 0,
            "chord_x": 10,
            "chord_y": 0,
            "tol_mode": "deviation",
            "tol_upper": 0.2,
            "tol_lower": 0.05,
        },
    )
    assert rad["tolerance"]["lower_text"].startswith("-")
    dia = await _call(
        client,
        "dimension_diameter",
        {
            "x1": -10,
            "y1": 0,
            "x2": 10,
            "y2": 0,
            "tol_mode": "deviation",
            "tol_upper": 0.035,
            "tol_lower": -0.022,
        },
    )
    assert dia["tolerance"]["upper_text"].startswith("+")
    assert dia["tolerance"]["lower_text"].startswith("+")
    assert any("tol_lower" in w for w in dia.get("warnings") or [])


@pytest.mark.asyncio
async def test_no_tolerance_block_outside_deviation_mode(client):
    out = await _call(client, "dimension_linear", _linear())
    assert "tolerance" not in out


@pytest.mark.asyncio
async def test_fit_does_not_warn(client):
    out = await _call(
        client, "dimension_diameter", {"x1": -10, "y1": 0, "x2": 10, "y2": 0, "fit": "p6"}
    )
    assert out["tolerance"]["lower_text"].startswith("+")
    assert not [w for w in out.get("warnings") or [] if "tol_lower" in w]


def test_texts_follow_the_renderer_rule():
    assert deviation_texts(0.3, 0.1) == ("+0.30", "-0.10")
    assert deviation_texts(0.3, -0.1) == ("+0.30", "+0.10")


@pytest.mark.asyncio
async def test_tol_lower_description_is_shared(client):
    tools = {t.name: t for t in server._local_tool_components()}
    descs = set()
    for name in ("dimension_linear", "dimension_radius", "dimension_diameter"):
        prop = tools[name].parameters["properties"]["tol_lower"]
        descs.add(prop.get("description"))
    assert len(descs) == 1, descs
    (desc,) = descs
    assert desc and "magnitude" in desc
    assert desc == server.TOL_LOWER_DESCRIPTION
