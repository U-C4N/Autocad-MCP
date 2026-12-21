"""markup_ingest (AC9): red ink on a scanned sheet traced back into the drawing.

The scan is synthetic and its truth is the positions it drew: an A3 landscape
sheet at 10 px/mm, the frame from (10, 10) to (410, 287) mm, a red line and a
red three-point polyline, then rotated 2 degrees, scaled to 90 % and given
Gaussian noise (sigma 8, fixed seed). Sheet millimetres are measured with y
upward, so a sheet point (x, y) is the pixel (10 x, 2970 - 10 y) before the
transform. Called the way a client calls it, through
``fastmcp.Client(server.mcp)`` on a fresh headless document.
"""

from __future__ import annotations

import math
import sys
from collections import Counter

import pytest
import pytest_asyncio
from fastmcp import Client

import server

np = pytest.importorskip("numpy")
Image = pytest.importorskip("PIL.Image")
ImageDraw = pytest.importorskip("PIL.ImageDraw")

pytestmark = pytest.mark.asyncio

PX_PER_MM = 10
SHEET_W, SHEET_H = 420, 297
FRAME = [10.0, 10.0, 410.0, 287.0]
LINE = [(100.0, 100.0), (200.0, 150.0)]
POLY = [(250.0, 200.0), (300.0, 220.0), (320.0, 260.0)]
STROKES = [LINE, POLY]
RED = (220, 20, 20)


def _px(x_mm: float, y_mm: float) -> tuple[float, float]:
    return x_mm * PX_PER_MM, (SHEET_H - y_mm) * PX_PER_MM


def _scan(path, *, bow_mm: float = 0.0, frame: bool = True, red: bool = True) -> str:
    """Draw the sheet, rotate it 2 degrees, scale it to 90 %, add noise, save a PNG."""
    image = Image.new("RGB", (SHEET_W * PX_PER_MM, SHEET_H * PX_PER_MM), "white")
    draw = ImageDraw.Draw(image)
    if frame:
        x0, y0, x1, y1 = FRAME
        bottom_left, bottom_right = _px(x0, y0), _px(x1, y0)
        top_left, top_right = _px(x0, y1), _px(x1, y1)
        draw.line([top_right, bottom_right, bottom_left, top_left], fill="black", width=3)
        if bow_mm:
            top = []
            for i in range(201):
                x = x0 + (x1 - x0) * i / 200
                t = (x - (x0 + x1) / 2) / ((x1 - x0) / 2)
                top.append(_px(x, y1 + bow_mm * (1.0 - t * t)))
            draw.line(top, fill="black", width=3, joint="curve")
        else:
            draw.line([top_left, top_right], fill="black", width=3)
    if red:
        for stroke in STROKES:
            draw.line([_px(*p) for p in stroke], fill=RED, width=5, joint="curve")
    image = image.rotate(2.0, resample=Image.BILINEAR, expand=True, fillcolor="white")
    image = image.resize(
        (round(image.width * 0.9), round(image.height * 0.9)), resample=Image.BILINEAR
    )
    pixels = np.asarray(image).astype(np.int16)
    noise = np.random.default_rng(20261221).normal(0.0, 8.0, pixels.shape)
    noisy = np.clip(pixels + np.rint(noise), 0, 255).astype(np.uint8)
    Image.fromarray(noisy).save(path)
    return str(path)


@pytest.fixture(scope="module")
def scans(tmp_path_factory):
    folder = tmp_path_factory.mktemp("markup")
    return {
        "clean": _scan(folder / "clean.png"),
        "bowed": _scan(folder / "bowed.png", bow_mm=5.0),
        "blank": _scan(folder / "blank.png", frame=False, red=False),
    }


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


def _ends(points) -> list[tuple[float, float]]:
    return [tuple(points[0]), tuple(points[-1])]


def _match(polylines) -> dict[int, list]:
    """Each drawn stroke -> the traced polyline whose end points lie nearest it."""
    found = {}
    for index, stroke in enumerate(STROKES):
        want = _ends(stroke)

        def gap(points, want=want):
            a, b = _ends(points)
            forward = max(math.dist(a, want[0]), math.dist(b, want[1]))
            backward = max(math.dist(a, want[1]), math.dist(b, want[0]))
            return min(forward, backward)

        best = min(polylines, key=lambda row: gap(row["points"]))
        found[index] = (gap(best["points"]), best)
    return found


async def _layer_counts(client) -> Counter:
    listed = await call(client, "entity_list", {"limit": 1000, "fields": ["handle", "layer"]})
    rows = listed["result"] if isinstance(listed, dict) and "result" in listed else listed
    return Counter(row["layer"] for row in rows)


async def _layers(client) -> dict:
    listed = await call(client, "layer_list")
    rows = listed["result"] if isinstance(listed, dict) and "result" in listed else listed
    return {row["name"]: row for row in rows}


# -- the dry run ---------------------------------------------------------------


async def test_the_dry_run_aligns_the_frame_and_traces_both_strokes(client, scans):
    before = await _layer_counts(client)
    result = await call(
        client, "markup_ingest", {"image_path": scans["clean"], "frame": FRAME, "dry_run": True}
    )
    assert result["ok"] is True and result["dry_run"] is True
    assert result["alignment_error_mm"] <= 1.0, result["alignment_error_mm"]
    assert len(result["polylines"]) == 2, result["polylines"]
    for index, (gap, row) in _match(result["polylines"]).items():
        assert gap <= 2.0, (index, gap, row["points"])
    # The traced polyline keeps its bend; the straight line needs no vertex.
    poly = _match(result["polylines"])[1][1]["points"]
    assert len(poly) >= 3
    assert min(math.dist(p, POLY[1]) for p in poly) <= 2.0
    assert result["created"] == []
    assert await _layer_counts(client) == before
    assert "MARKUP" not in await _layers(client)


async def test_a_bowed_frame_reports_the_misalignment(client, scans):
    result = await call(
        client, "markup_ingest", {"image_path": scans["bowed"], "frame": FRAME, "dry_run": True}
    )
    assert result["alignment_error_mm"] > 1.0, result["alignment_error_mm"]


# -- the apply -----------------------------------------------------------------


async def test_the_apply_adds_exactly_the_traced_polylines_on_markup(client, scans):
    await call(client, "entity_create_line", {"x1": 0, "y1": 0, "x2": 50, "y2": 0, "layer": "0"})
    await call(client, "entity_create_circle", {"cx": 30, "cy": 30, "radius": 5})
    before = await _layer_counts(client)
    assert "MARKUP" not in await _layers(client)

    dry = await call(client, "markup_ingest", {"image_path": scans["clean"], "frame": FRAME})
    applied = await call(
        client,
        "markup_ingest",
        {"image_path": scans["clean"], "frame": FRAME, "dry_run": False},
    )
    assert applied["dry_run"] is False
    assert applied["layer"] == "MARKUP" and applied["layer_created"] is True
    assert len(applied["created"]) == len(dry["polylines"]) == 2

    after = await _layer_counts(client)
    assert after["MARKUP"] == 2
    del after["MARKUP"]
    assert after == before, "nothing outside the markup layer may change"

    layer = (await _layers(client))["MARKUP"]
    assert layer["color"] == 1
    for row in applied["created"]:
        got = await call(client, "entity_get", {"handle": row["handle"]})
        assert got["type"] == "LWPOLYLINE" and got["layer"] == "MARKUP"
    traced = sorted(tuple(map(tuple, p["points"])) for p in dry["polylines"])
    written = sorted(tuple(map(tuple, p["points"])) for p in applied["created"])
    assert traced == written


# -- refusals ------------------------------------------------------------------


async def test_an_image_without_a_frame_is_refused(client, scans):
    payload = await refused(client, "markup_ingest", {"image_path": scans["blank"], "frame": FRAME})
    assert payload["kind"] == "invalid_args"
    assert "no frame found" in payload["message"]


async def test_a_malformed_frame_is_refused(client, scans):
    payload = await refused(
        client, "markup_ingest", {"image_path": scans["clean"], "frame": [10, 10, 10, 287]}
    )
    assert payload["kind"] == "invalid_args"


async def test_a_path_outside_allowed_paths_is_refused_like_image_attach(
    client, scans, tmp_path, monkeypatch
):
    import config
    from config import Settings

    allowed = tmp_path / "allowed"
    allowed.mkdir()
    monkeypatch.setenv("ALLOWED_PATHS", str(allowed))
    monkeypatch.setattr(config, "settings", Settings())

    ours = await refused(client, "markup_ingest", {"image_path": scans["clean"], "frame": FRAME})
    theirs = await refused(client, "image_attach", {"path": scans["clean"]})
    assert ours["kind"] == theirs["kind"] == "path_refused"
    assert "not inside any allowed directory" in ours["message"]


async def test_without_numpy_the_tool_is_refused_with_the_capability(client, scans, monkeypatch):
    from backends.base import UnsupportedCapabilityError
    from engineering import markup

    monkeypatch.setitem(sys.modules, "numpy", None)
    with pytest.raises(UnsupportedCapabilityError) as excinfo:
        markup.require_raster()
    assert excinfo.value.capability == "raster_markup"
    assert "pdf" in str(excinfo.value)

    payload = await refused(client, "markup_ingest", {"image_path": scans["clean"], "frame": FRAME})
    assert payload["kind"] == "unsupported"
    assert payload["capability"] == "raster_markup"
    assert "[pdf]" in payload["message"]


async def test_both_engines_declare_the_capability():
    from backends.com_backend import ComBackend
    from backends.ezdxf_backend import EzdxfBackend

    for backend in (EzdxfBackend(), ComBackend()):
        features = backend.capabilities().to_dict()["features"]
        assert "raster_markup" in features
