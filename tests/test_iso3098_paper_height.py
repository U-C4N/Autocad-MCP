"""#25 / AC9: the ISO 3098 lettering check grades the plotted paper height.

A raw DIMTXT below 2.5 used to be a warning on every drawing, also on a
drawing declaring metres whose dimensions plot at 2.5 mm at 1:100. Below 2.5
the check now grades ``DIMTXT x DIMSCALE x unit_mm x s`` on an inch / foot /
cm / m drawing, where ``s`` is the held plan's scale or the stored annotation
scale; the raw reading stands when no scale is known, or when the declared
unit contradicts the content (paper height over 20 mm, or model extents
beyond twice the sheet's long side).
"""

from __future__ import annotations

import pytest

from engineering.critique import _check_dimension_legibility
from engineering.qa_coverage import CoverageLedger


def _set(backend, *, insunits, dimtxt, dimscale=1.0):
    header = backend._doc.header
    header["$INSUNITS"] = insunits
    header["$DIMTXT"] = dimtxt
    header["$DIMSCALE"] = dimscale


def _lettering(issues):
    return [i for i in issues if "dimtxt" in (i.detail or {})]


def _legibility_rows(ledger):
    return [r for r in ledger.rows if r.lane == "dimension_legibility"]


async def _metre_drawing(backend, *, length, dimtxt, scale, dimscale=1.0, sheet="A3"):
    _set(backend, insunits=6, dimtxt=dimtxt, dimscale=dimscale)
    if length:
        backend._doc.modelspace().add_line((0, 0), (length, 0))
    if scale is not None:
        await backend.drawing_plan("iso3098 paper height", sheet_size=sheet, scale=scale)


@pytest.mark.asyncio
async def test_a_metre_drawing_at_1_100_letters_at_2_5_mm(backend):
    await _metre_drawing(backend, length=30, dimtxt=0.25, scale=0.01)
    ledger = CoverageLedger()
    assert _lettering(_check_dimension_legibility(backend, ledger)) == []
    rows = _legibility_rows(ledger)
    assert rows and all(r.status == "checked" for r in rows)


@pytest.mark.asyncio
async def test_a_metre_drawing_lettered_at_1_mm_on_paper_is_one_warning(backend):
    await _metre_drawing(backend, length=30, dimtxt=0.1, scale=0.01)
    (issue,) = _lettering(_check_dimension_legibility(backend, CoverageLedger()))
    assert issue.severity == "warning"
    assert issue.detail["paper_mm"] == pytest.approx(1.0)
    assert not issue.detail.get("units_contradicted", False)
    assert issue.detail["insunits"] == 6
    assert issue.detail["scale"] == pytest.approx(0.01)


@pytest.mark.asyncio
async def test_the_annotation_scale_grades_like_a_plan(backend):
    await _metre_drawing(backend, length=30, dimtxt=0.25, scale=None)
    await backend.system_set_variable("CANNOSCALE", "1:100")
    assert _lettering(_check_dimension_legibility(backend, CoverageLedger())) == []


@pytest.mark.asyncio
async def test_extents_beyond_the_sheet_contradict_the_declared_metres(backend):
    await _metre_drawing(backend, length=4000, dimtxt=1.0, scale=0.01)
    (issue,) = _lettering(_check_dimension_legibility(backend, CoverageLedger()))
    assert issue.detail["dimtxt"] == 1.0
    assert issue.detail["minimum"] == 2.5
    assert issue.detail["units_contradicted"] is True


@pytest.mark.asyncio
async def test_a_paper_height_over_20_mm_contradicts_the_declared_metres(backend):
    await _metre_drawing(backend, length=0, dimtxt=1.0, scale=1.0)
    (issue,) = _lettering(_check_dimension_legibility(backend, CoverageLedger()))
    assert issue.detail["dimtxt"] == 1.0
    assert issue.detail["units_contradicted"] is True
    assert issue.detail["paper_mm"] == pytest.approx(1000.0)


@pytest.mark.asyncio
async def test_no_scale_known_keeps_the_raw_reading_and_names_the_fix(backend):
    await _metre_drawing(backend, length=30, dimtxt=0.25, scale=None)
    (issue,) = _lettering(_check_dimension_legibility(backend, CoverageLedger()))
    assert issue.detail["dimtxt"] == 0.25
    assert "drawing_plan" in issue.message
    assert "annotation_scale" in issue.message


@pytest.mark.asyncio
@pytest.mark.parametrize("insunits", [4, 0])
async def test_millimetre_and_unitless_drawings_are_graded_as_before(backend, insunits):
    _set(backend, insunits=insunits, dimtxt=1.0)
    await backend.drawing_plan("iso3098 paper height", sheet_size="A3", scale=0.01)
    (issue,) = _lettering(_check_dimension_legibility(backend, CoverageLedger()))
    assert issue.detail == {"dimtxt": 1.0, "minimum": 2.5}
    assert issue.message == (
        "Dimension text is 1 mm; ISO 3098 sets the minimum lettering height at 2.5 mm."
    )


@pytest.mark.asyncio
async def test_a_raw_2_5_passes_without_a_plan(backend):
    await _metre_drawing(backend, length=30, dimtxt=2.5, scale=None)
    assert _lettering(_check_dimension_legibility(backend, CoverageLedger())) == []


@pytest.mark.asyncio
async def test_dimscale_zero_counts_as_one(backend):
    await _metre_drawing(backend, length=30, dimtxt=0.25, scale=0.01, dimscale=0.0)
    assert _lettering(_check_dimension_legibility(backend, CoverageLedger())) == []
