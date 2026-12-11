"""``nest_parts`` (1.8.1): a drawing's parts laid out on stock sheets with the least scrap.

The gate: every copy is read back off the drawing - its area equal to its
source's, every gap between two parts of a sheet at least the spacing, every
outline inside the margin - and what lies inside a part (a hole, a marking)
travels with it.
"""

from __future__ import annotations

import json

import numpy as np
import pytest
from fastmcp import Client

import server
from engineering.errors import InvalidArgsError
from engineering.nesting import nest_parts, packer
from engineering.nesting.geometry import congruent_angle, polygon_area, polygon_distance, rotate
from engineering.nesting.packer import Shape, pack

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def _coarse_search(monkeypatch):
    """A coarser search grid keeps each run to a second; the guarantees do not depend on it."""
    monkeypatch.setattr(packer, "COARSE_CELLS", 40_000)


def _rect(x, y, w, h):
    return [[x, y], [x + w, y], [x + w, y + h], [x, y + h]]


async def _slot(backend, x, y, length=300.0, width=100.0):
    """A slot: a rectangle with two semicircular ends (bulge arcs)."""
    r = width / 2
    points = [[x + r, y], [x + length - r, y], [x + length - r, y + width], [x + r, y + width]]
    return await backend.entity_create_polyline(points, closed=True, bulges=[0, 1, 0, 1])


async def test_parts_holes_and_marks_travel_and_the_layout_measures_clean(backend):
    plate = await backend.entity_create_polyline(_rect(0, 0, 400, 300), closed=True)
    hole = await backend.entity_create_circle(200, 150, 40)
    mark = await backend.entity_create_text("P1", 50, 50, height=20)
    slot = await _slot(backend, 0, 500)
    tri = await backend.entity_create_polyline([[600, 0], [1000, 0], [600, 350]], closed=True)

    result = await nest_parts(
        backend, sheet_width=1200, sheet_height=800, spacing=5, margin=10, effort="quick"
    )

    assert result["parts"]["found"] == 3
    assert result["parts"]["moved_with_parts"] == 2  # the hole and the text
    assert result["parts"]["nested"] == 3 and result["omitted"] == []
    assert result["sheets_used"] == 1
    check = result["check"]
    assert check["spacing_ok"] and check["inside_margin"] and check["dimensions_preserved"]
    assert check["min_gap"] >= 5.0
    rows = {row["part"]: row for row in result["placements"]}
    assert set(rows) == {plate.handle, slot.handle, tri.handle}
    assert len(rows[plate.handle]["handles"]) == 3
    # the copied hole is still inside the copied plate, at the same offset from its corners
    doc = backend._doc
    copy_plate, copy_hole = (doc.entitydb[h] for h in rows[plate.handle]["handles"][:2])
    corners = np.array([(p[0], p[1]) for p in copy_plate.get_points("xy")])
    centre = np.array([copy_hole.dxf.center.x, copy_hole.dxf.center.y])
    assert np.allclose(np.sort(np.hypot(*(corners - centre).T)), [250.0] * 4)
    assert copy_hole.dxf.radius == pytest.approx(40.0)
    # the sources are untouched
    assert [tuple(p) for p in doc.entitydb[plate.handle].get_points("xy")] == [
        (0, 0),
        (400, 0),
        (400, 300),
        (0, 300),
    ]
    assert hole.handle in doc.entitydb and mark.handle in doc.entitydb

    # a second run never takes the first run's copies for parts
    again = await nest_parts(
        backend, sheet_width=1200, sheet_height=800, effort="quick", dry_run=True
    )
    assert again["parts"]["found"] == 3


async def test_dry_run_draws_nothing(backend):
    await backend.entity_create_polyline(_rect(0, 0, 200, 100), closed=True)
    before = await backend.entity_count()
    result = await nest_parts(
        backend, sheet_width=1000, sheet_height=500, quantity=4, effort="quick", dry_run=True
    )
    assert result["dry_run"] is True and result["parts"]["copies"] == 4
    assert len(result["placements"]) == 4 and "handles" not in result["placements"][0]
    assert await backend.entity_count() == before


async def test_a_part_longer_than_the_sheet_turns_or_is_omitted(backend):
    await backend.entity_create_polyline(_rect(0, 0, 1200, 300), closed=True)
    turned = await nest_parts(
        backend, sheet_width=1000, sheet_height=1500, effort="quick", dry_run=True
    )
    assert turned["parts"]["nested"] == 1
    assert turned["placements"][0]["rotation"] in (90.0, 270.0)
    fixed = await nest_parts(
        backend, sheet_width=1000, sheet_height=1500, rotation_step=0, effort="quick", dry_run=True
    )
    assert fixed["parts"]["nested"] == 0
    assert "larger than the sheet" in fixed["omitted"][0]["reason"]


async def test_a_block_reference_is_one_part(backend):
    await backend.block_define(
        "NEST_TEST_PART",
        [
            {"type": "polyline", "points": _rect(0, 0, 300, 200), "closed": True},
            {"type": "circle", "cx": 150, "cy": 100, "r": 30},
        ],
    )
    ref = await backend.block_insert("NEST_TEST_PART", 50, 50)
    result = await nest_parts(backend, sheet_width=1000, sheet_height=500, effort="quick")
    assert result["parts"]["found"] == 1
    copy = backend._doc.entitydb[result["placements"][0]["handles"][0]]
    assert copy.dxftype() == "INSERT" and copy.dxf.name == "NEST_TEST_PART"
    assert ref.handle != copy.dxf.handle
    assert result["check"]["dimensions_preserved"]


async def test_refusals_name_the_argument(backend):
    await backend.entity_create_polyline(_rect(0, 0, 100, 100), closed=True)
    with pytest.raises(InvalidArgsError, match="rotation_step"):
        await nest_parts(backend, rotation_step=7, dry_run=True)
    with pytest.raises(InvalidArgsError, match="margin"):
        await nest_parts(backend, sheet_width=100, sheet_height=100, margin=50, dry_run=True)
    with pytest.raises(InvalidArgsError, match="handles: FFFF"):
        await nest_parts(backend, handles=["FFFF"], dry_run=True)
    line = await backend.entity_create_line(500, 0, 600, 0)
    with pytest.raises(InvalidArgsError, match="not a closed outline"):
        await nest_parts(backend, handles=[line.handle], dry_run=True)
    with pytest.raises(InvalidArgsError, match="labels: unknown key 'waste'"):
        await nest_parts(backend, labels={"waste": "x"}, dry_run=True)


async def test_every_sheet_gets_a_title_block_in_the_callers_words(backend):
    """The tool writes the numbers; the words are the caller's, in any language."""
    await backend.entity_create_polyline(_rect(0, 0, 600, 400), closed=True)
    words = {"sheet": "板材", "scrap": "废料", "fill": "利用率", "summary": "排样汇总"}
    result = await nest_parts(
        backend, sheet_width=1000, sheet_height=500, quantity=3, effort="quick", labels=words
    )
    assert result["sheets_used"] == 3 and result["summary_block"]
    doc = backend._doc
    for row in result["sheets"]:
        assert row["fill_pct"] + row["scrap_pct"] == pytest.approx(100, abs=0.11)
        label = doc.entitydb[row["label"]].dxf.text
        assert (
            label.startswith(f"板材 {row['sheet']}/3") and f"废料 {row['scrap_pct']:.1f} %" in label
        )
    # the last sheet keeps its offcut: fill and scrap are of the length it used
    last = result["sheets"][-1]
    assert result["scrap_by_sheet_pct"][-1] == last["scrap_pct"]
    assert last["fill_pct"] > result["utilization"]["by_sheet_pct"][-1]
    cells = [
        e.plain_text()
        for e in doc.modelspace()
        if e.dxftype() == "MTEXT" and e.dxf.layer == "NEST_LABEL"
    ]
    assert {"废料", "利用率", "排样汇总", "OFFCUT", "SIZE"} <= set(cells)
    # a rerun takes none of it for a part
    again = await nest_parts(backend, sheet_width=1000, sheet_height=500, dry_run=True)
    assert again["parts"]["found"] == 1


async def test_an_empty_drawing_is_refused(backend):
    with pytest.raises(ValueError, match="no closed outline"):
        await nest_parts(backend, dry_run=True)


async def test_the_tool_answers_through_the_server(backend, monkeypatch):
    await backend.entity_create_polyline(_rect(0, 0, 600, 400), closed=True)
    monkeypatch.setattr(server, "_backend", lambda ctx: backend)
    async with Client(server.mcp) as client:
        ok = await client.call_tool(
            "nest_parts",
            {"sheet_width": 1000, "sheet_height": 500, "quantity": 3, "effort": "quick"},
        )
        body = json.loads(ok.content[0].text)
        assert body["sheets_used"] == 3 and body["check"]["spacing_ok"]
        bad = await client.call_tool("nest_parts", {"rotation_step": 7}, raise_on_error=False)
        assert bad.is_error and bad.structured_content["kind"] == "invalid_args"


async def test_packed_outlines_keep_the_spacing_exactly():
    """The raster guarantee, on bare polygons: no two parts closer than the spacing."""
    shapes = [
        Shape(
            0, [np.array([[0, 0], [300, 0], [0, 260]], float)], 39000.0, (0.0, 90.0, 180.0, 270.0)
        ),
        Shape(1, [np.array([[0, 0], [250, 0], [250, 120], [0, 120]], float)], 30000.0, (0.0, 90.0)),
    ]
    instances = [shapes[0]] * 5 + [shapes[1]] * 4
    best, report = pack(instances, width=900, height=600, margin=10, r=2.5, effort="quick")
    assert best.unplaced == [] and report["trials"] >= 1
    for sheet in best.sheets:
        outlines = [rotate(instances[p.instance].polys[0], p.angle) for p in sheet]
        placed = [o - o.min(axis=0) + (p.x, p.y) for o, p in zip(outlines, sheet, strict=True)]
        for a in range(len(placed)):
            assert placed[a].min() >= 10 - 1e-9
            for b in range(a + 1, len(placed)):
                assert polygon_distance(placed[a], placed[b]) >= 5.0 - 1e-9


async def test_congruent_parts_are_recognised_in_any_allowed_turn():
    part = np.array([[0, 0], [120, 0], [120, 40], [30, 90], [0, 90]], float)
    turned = rotate(part, 90.0) + (500, 500)
    assert congruent_angle(part, turned - turned.min(axis=0), (0, 90, 180, 270), 1e-6) == 90.0
    mirrored = part * (-1, 1)
    assert congruent_angle(part, mirrored - mirrored.min(axis=0), (0, 90, 180, 270), 1e-6) is None
    assert polygon_area(part) == pytest.approx(30 * 90 + 0.5 * (90 + 40) * 90)
