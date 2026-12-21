"""AC14: a dimension's tolerance texts follow its own DIMTDEC / DIMTZIN.

Stage 1 reported the drawn deviation texts (#24) at a fixed two decimals; a
dimension drawn under a style with DIMTDEC 3 shows ``+0.035``, so the report
read ``+0.04`` beside it. The texts are now formatted at the drawn dimension's
effective tolerance precision (its override, else its style) - read back by
the read-only contract method ``dimension_tolerance_format`` - and fall back to
DIMTDEC 2 / DIMTZIN 0 with ``precision_source: "default"`` when it cannot be read.
"""

from __future__ import annotations

import pytest
import pytest_asyncio
from fastmcp import Client

import server
from backends import com_backend as cb
from engineering.tolerances import deviation_report, deviation_texts

#: The backends the client's lifespan made, newest last.
_MADE: list = []


@pytest_asyncio.fixture
async def client(monkeypatch):
    monkeypatch.setenv("AUTOCAD_MCP_BACKEND", "ezdxf")
    real = server._make_backend

    async def capturing(*args, **kwargs):
        made = await real(*args, **kwargs)
        _MADE.append(made)
        return made

    monkeypatch.setattr(server, "_make_backend", capturing)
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
async def test_a_dimtdec_3_style_reports_three_decimals(client):
    from engineering.standards.dimstyles import DIM_VARIABLE_WHITELIST

    await _call(client, "dimstyle_create", {"name": "TOL3", "preset": "iso-25"})
    if "DIMTDEC" in DIM_VARIABLE_WHITELIST:
        await _call(client, "dimstyle_modify", {"name": "TOL3", "overrides": {"DIMTDEC": 3}})
    else:
        # DIMTDEC is outside the dimstyle_modify whitelist: set it on the style
        # through the running backend's own ezdxf document.
        _MADE[-1]._require_doc().dimstyles.get("TOL3").dxf.dimtdec = 3
    await _call(client, "dimstyle_set_current", {"name": "TOL3"})

    out = await _call(
        client, "dimension_linear", _linear(tol_mode="deviation", tol_upper=0.035, tol_lower=0.012)
    )
    tol = out["tolerance"]
    assert tol["upper_text"] == "+0.035"
    assert tol["lower_text"] == "-0.012"
    assert tol["precision_source"] == "dimension"


@pytest.mark.asyncio
async def test_the_default_style_keeps_the_stage_1_texts(client):
    out = await _call(
        client, "dimension_linear", _linear(tol_mode="deviation", tol_upper=0.3, tol_lower=0.1)
    )
    tol = out["tolerance"]
    assert (tol["upper_text"], tol["lower_text"]) == deviation_texts(0.3, 0.1) == ("+0.30", "-0.10")
    assert tol["precision_source"] == "dimension"


@pytest.mark.asyncio
async def test_the_headless_reader_reads_the_override_before_the_style():
    from backends.ezdxf_backend import EzdxfBackend

    backend = EzdxfBackend()
    await backend.connect()
    await backend.drawing_new()
    info = await backend.dimension_linear(0, 0, 50, 0, 25, -10, 0, None, 0.3, 0.1, "deviation")
    assert await backend.dimension_tolerance_format(info.handle) == {"dimtdec": 2, "dimtzin": 0}

    dim = backend._require_doc().entitydb[info.handle]
    override = dim.override()
    override.update({"dimtdec": 4, "dimtzin": 8})
    override.commit()
    assert await backend.dimension_tolerance_format(info.handle) == {"dimtdec": 4, "dimtzin": 8}

    line = await backend.entity_create_line(0, 0, 1, 1)
    assert await backend.dimension_tolerance_format(line.handle) is None
    assert await backend.dimension_tolerance_format("FFFFF") is None


def test_the_reader_is_read_only():
    assert "dimension_tolerance_format" not in cb._MUTATING_METHODS
    assert not getattr(cb.ComBackend.dimension_tolerance_format, "__acadmcp_mutating__", False)


class _FakeAcadDimension:
    TolerancePrecision = 3
    ToleranceSuppressLeadingZeros = False
    ToleranceSuppressTrailingZeros = True


def test_the_live_reader_maps_the_activex_properties():
    assert cb._tolerance_format_of(_FakeAcadDimension()) == {"dimtdec": 3, "dimtzin": 8}

    class _Both(_FakeAcadDimension):
        ToleranceSuppressLeadingZeros = True

    assert cb._tolerance_format_of(_Both()) == {"dimtdec": 3, "dimtzin": 12}

    class _NotADimension:
        pass

    assert cb._tolerance_format_of(_NotADimension()) is None


def test_an_unreadable_format_falls_back_to_dimtdec_2():
    tol, _warnings = deviation_report(0.035, 0.012, "deviation", fmt=None)
    assert (tol["upper_text"], tol["lower_text"]) == deviation_texts(0.035, 0.012, 2, 0)
    assert tol["upper_text"] == "+0.04" and tol["lower_text"] == "-0.01"
    assert tol["precision_source"] == "default"

    tol, _warnings = deviation_report(0.035, 0.012, "deviation", fmt={"dimtdec": 3, "dimtzin": 8})
    assert (tol["upper_text"], tol["lower_text"]) == ("+0.035", "-0.012")
    assert tol["precision_source"] == "dimension"


class _Ctx:
    def __init__(self, backend):
        self.lifespan_context = {"backend": backend}


class _Unreadable:
    name = "com"

    async def dimension_tolerance_format(self, handle):
        return None


@pytest.mark.asyncio
async def test_the_tool_reports_default_when_the_reader_answers_none():
    out = await server._with_tolerance(
        _Ctx(_Unreadable()), {"handle": "1A"}, 0.035, 0.012, "deviation", None
    )
    tol = out["tolerance"]
    assert tol["precision_source"] == "default"
    assert (tol["upper_text"], tol["lower_text"]) == ("+0.04", "-0.01")
