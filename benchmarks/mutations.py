"""The critique mutation table: seed one known fault, see which focus catches it.

One clean reference drawing is built through the in-memory server on the
headless engine - a 120 x 80 plate of four LINEs with a 30 mm hole on the ISO
mech layers, dimensioned by ``dimension_auto``, and a small P&ID loop of two
tagged instruments (FT-101, FIC-101) joined by an electric signal line - and
``drawing_critique(focus=None)`` must return nothing on it. Every mutation is
then applied to a fresh copy of that file, through the tools or, for a hand
edit the tools do not offer, through ezdxf on the copy, and the critique runs
again. A row records the focuses that reported anything (``caught_by``) and
whether the focus the fault belongs to is among them (``caught``).

What is caught is measured, not arranged: every mutation states its fault
before the run, none is tuned so that a focus catches it, and a mutation its
expected focus misses stays in the table as a miss.

    python -m benchmarks.mutations                 # write the published table
    python -m benchmarks.mutations --out FILE      # write elsewhere
    python -m benchmarks.mutations --check         # exit 1 when a fresh run differs
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import shutil
import sys
import tempfile
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
PUBLISHED = REPO / "benchmarks" / "results" / "published" / "mutation-catch.json"
SCHEMA = "mutation-catch/1.0"

#: Fields of a report that vary between two identical runs.
VOLATILE = ("generated_at",)

# The reference geometry (drawing units, mm).
PLATE_W, PLATE_H = 120.0, 80.0
HOLE = (60.0, 40.0, 15.0)
FT_AT = (300.0, 0.0)
FIC_AT = (360.0, 0.0)


# ── the in-memory server ─────────────────────────────────────────────────────


@contextlib.contextmanager
def _environment(**values):
    """Set (or with None remove) environment variables; restore them on exit."""
    saved = {name: os.environ.get(name) for name in values}
    try:
        for name, value in values.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        yield
    finally:
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


@contextlib.asynccontextmanager
async def _served():
    """A ``fastmcp.Client`` on ``server.mcp`` over the headless engine only.

    The backend factory is replaced so the lifespan can never attach to a
    running AutoCAD, and the durable journal opens in a private temporary
    folder unless the caller (the test suite) already named one.
    """
    from fastmcp import Client

    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    import server
    from backends.ezdxf_backend import EzdxfBackend

    async def make():
        backend = EzdxfBackend()
        await backend.connect()
        await backend.drawing_new()
        return backend

    state = os.environ.get("ACADMCP_STATE_DIR")
    own_state = None
    if not state:
        own_state = tempfile.mkdtemp(prefix="acadmcp-mutations-state-")
        state = own_state
    original = server._make_backend
    server._make_backend = make
    try:
        with _environment(AUTOCAD_MCP_BACKEND="ezdxf", ACADMCP_STATE_DIR=state):
            async with Client(server.mcp) as client:
                yield client
    finally:
        server._make_backend = original
        if own_state:
            shutil.rmtree(own_state, ignore_errors=True)


async def _call(client, tool: str, args: dict | None = None) -> Any:
    result = await client.call_tool(tool, args or {}, raise_on_error=False)
    payload = result.structured_content
    if result.is_error:
        raise RuntimeError(f"{tool} failed: {payload or result.content}")
    if isinstance(payload, dict) and set(payload) == {"result"}:
        return payload["result"]
    return payload if payload is not None else result.data


async def _critique(client) -> list[dict]:
    return await _call(client, "drawing_critique", {"focus": None})


# ── the reference drawing ────────────────────────────────────────────────────


async def _build_reference(client, path: Path) -> None:
    await _call(client, "drawing_new", {})
    await _call(client, "drawing_apply_iso_layers", {"standard": "mech"})
    w, h = PLATE_W, PLATE_H
    for x1, y1, x2, y2 in ((0, 0, w, 0), (w, 0, w, h), (w, h, 0, h), (0, h, 0, 0)):
        await _call(
            client,
            "entity_create_line",
            {"x1": x1, "y1": y1, "x2": x2, "y2": y2, "layer": "GEOMETRY"},
        )
    cx, cy, r = HOLE
    await _call(
        client, "entity_create_circle", {"cx": cx, "cy": cy, "radius": r, "layer": "GEOMETRY"}
    )
    await _call(client, "dimension_auto", {"selector": {"layer": "GEOMETRY"}})
    ft = await _call(
        client,
        "pid_symbol_insert",
        {"symbol": "instrument", "x": FT_AT[0], "y": FT_AT[1], "tag": "FT-101"},
    )
    fic = await _call(
        client,
        "pid_symbol_insert",
        {
            "symbol": "instrument",
            "x": FIC_AT[0],
            "y": FIC_AT[1],
            "tag": "FIC-101",
            "type": "dcs",
            "location": "primary",
        },
    )
    await _call(
        client,
        "pid_line_draw",
        {
            "from_": {"handle": ft["handle"]},
            "to": {"handle": fic["handle"]},
            "line_class": "electric",
        },
    )
    await _call(client, "drawing_save_as", {"path": str(path)})


def reference_drawing(folder) -> Path:
    """Build the clean reference drawing as ``<folder>/reference.dxf``."""
    path = Path(folder) / "reference.dxf"

    async def go():
        async with _served() as client:
            await _build_reference(client, path)

    asyncio.run(go())
    return path


def critique_file(path) -> list[dict]:
    """``drawing_critique(focus=None)`` on a saved drawing (the bare issue list)."""

    async def go():
        async with _served() as client:
            await _call(client, "drawing_open", {"path": str(path)})
            return await _critique(client)

    return asyncio.run(go())


def _references(path: Path) -> dict[str, Any]:
    """The reference's entities by role, read off the saved file."""
    import ezdxf

    doc = ezdxf.readfile(str(path))
    msp = doc.modelspace()
    refs: dict[str, Any] = {}
    w, h = PLATE_W, PLATE_H
    edges = {
        "bottom": ((0, 0), (w, 0)),
        "right": ((w, 0), (w, h)),
        "top": ((w, h), (0, h)),
        "left": ((0, h), (0, 0)),
    }
    for line in msp.query("LINE"):
        ends = (
            (round(line.dxf.start.x, 6), round(line.dxf.start.y, 6)),
            (round(line.dxf.end.x, 6), round(line.dxf.end.y, 6)),
        )
        for name, edge in edges.items():
            if ends == edge and line.dxf.layer == "GEOMETRY":
                refs[name] = line.dxf.handle
    for circle in msp.query("CIRCLE"):
        if circle.dxf.layer == "GEOMETRY":
            refs["hole"] = circle.dxf.handle
    for dim in msp.query("DIMENSION"):
        if abs(dim.get_measurement() - PLATE_W) < 1e-6 and "dim_width" not in refs:
            refs["dim_width"] = dim.dxf.handle
            refs["dim_width_points"] = (
                tuple(dim.dxf.defpoint2)[:2],
                tuple(dim.dxf.defpoint3)[:2],
                tuple(dim.dxf.defpoint)[:2],
            )
    for insert in msp.query("INSERT"):
        values = {a.dxf.tag: a.dxf.text for a in insert.attribs}
        tag = f"{values.get('FUNC', '')}-{values.get('LOOP', '')}"
        if tag in ("FT-101", "FIC-101"):
            refs[tag] = insert.dxf.handle
    missing = {"bottom", "right", "top", "left", "hole", "dim_width", "FT-101", "FIC-101"} - set(
        refs
    )
    if missing:
        raise RuntimeError(f"reference drawing lacks {sorted(missing)}")
    return refs


# ── the mutations ────────────────────────────────────────────────────────────

FileEdit = Callable[[Any, dict], None]
ToolEdit = Callable[[Any, dict], Awaitable[None]]


@dataclass(frozen=True)
class Mutation:
    """One seeded fault: its id, the focus it belongs to, and how it is made.

    ``file_edit(doc, refs)`` changes the copy with ezdxf before the server opens
    it (a hand edit no tool offers); ``tool_edit(client, refs)`` runs tools on
    the opened copy.
    """

    id: str
    expected_focus: str
    description: str
    file_edit: FileEdit | None = None
    tool_edit: ToolEdit | None = None


def _dim_text_override(doc, refs) -> None:
    dim = doc.entitydb[refs["dim_width"]]
    dim.dxf.text = "125"  # the geometry measures 120


def _illegal_tag(doc, refs) -> None:
    insert = doc.entitydb[refs["FT-101"]]
    for attrib in insert.attribs:
        if attrib.dxf.tag == "FUNC":
            attrib.dxf.text = "FCI"  # hand-retyped: FCI-101 is no ISA-5.1 function


async def _untrimmed_corner(client, refs) -> None:
    # the bottom edge overshoots the right corner by 5 mm
    await _call(client, "entity_edit_geometry", {"handle": refs["bottom"], "x2": PLATE_W + 5.0})


async def _corner_gap(client, refs) -> None:
    # the right edge starts 0.25 mm above the corner it should meet
    await _call(client, "entity_edit_geometry", {"handle": refs["right"], "y1": 0.25})


async def _lineweight(client, refs) -> None:
    await _call(client, "entity_set_properties", {"handle": refs["hole"], "lineweight": 70})


async def _color(client, refs) -> None:
    await _call(client, "entity_set_properties", {"handle": refs["top"], "color": 1})


async def _linetype(client, refs) -> None:
    await _call(client, "entity_set_properties", {"handle": refs["left"], "linetype": "HIDDEN"})


async def _duplicate_line(client, refs) -> None:
    await _call(client, "entity_copy", {"handle": refs["left"], "dx": 0.0, "dy": 0.0})


async def _duplicate_circle(client, refs) -> None:
    await _call(client, "entity_copy", {"handle": refs["hole"], "dx": 0.0, "dy": 0.0})


async def _construction(client, refs) -> None:
    await _call(client, "construction_xline", {"x": HOLE[0], "y": HOLE[1], "angle_deg": 0.0})


async def _layer_color(client, refs) -> None:
    await _call(client, "layer_modify", {"name": "GEOMETRY", "color": 3})


async def _layer_lineweight(client, refs) -> None:
    await _call(client, "layer_modify", {"name": "GEOMETRY", "lineweight": 30})


async def _dim_overlap(client, refs) -> None:
    (x1, y1), (x2, y2), (dx, dy) = refs["dim_width_points"]
    await _call(
        client,
        "dimension_linear",
        {"x1": x1, "y1": y1, "x2": x2, "y2": y2, "dim_x": dx, "dim_y": dy, "layer": "DIM"},
    )


async def _duplicate_tag(client, refs) -> None:
    # a copied bubble left with the tag of the one it was copied from
    await _call(
        client,
        "pid_symbol_insert",
        {
            "symbol": "instrument",
            "x": FIC_AT[0],
            "y": FIC_AT[1] + 40.0,
            "tag": "FIC-101",
            "type": "dcs",
            "location": "primary",
        },
    )


async def _dangling(client, refs) -> None:
    # the controller moved after its signal line was drawn
    await _call(client, "entity_move", {"handle": refs["FIC-101"], "dx": 0.0, "dy": 10.0})


MUTATIONS: tuple[Mutation, ...] = (
    Mutation(
        "dim_text_override",
        "dimension_truth",
        "the 120 mm width dimension's text overridden to 125",
        file_edit=_dim_text_override,
    ),
    Mutation(
        "untrimmed_corner",
        "untrimmed_corner",
        "the bottom edge overshoots the right corner by 5 mm",
        tool_edit=_untrimmed_corner,
    ),
    Mutation(
        "corner_gap",
        "untrimmed_corner",
        "the right edge starts 0.25 mm above the corner",
        tool_edit=_corner_gap,
    ),
    Mutation(
        "lineweight_not_bylayer",
        "property_override",
        "the hole's lineweight set to 0.70 mm instead of ByLayer",
        tool_edit=_lineweight,
    ),
    Mutation(
        "color_not_bylayer",
        "property_override",
        "the top edge coloured red (ACI 1) instead of ByLayer",
        tool_edit=_color,
    ),
    Mutation(
        "linetype_not_bylayer",
        "property_override",
        "the left edge given the HIDDEN linetype instead of ByLayer",
        tool_edit=_linetype,
    ),
    Mutation(
        "duplicate_entity",
        "duplicate_entities",
        "the left edge copied onto itself",
        tool_edit=_duplicate_line,
    ),
    Mutation(
        "duplicate_circle",
        "duplicate_entities",
        "the hole copied onto itself",
        tool_edit=_duplicate_circle,
    ),
    Mutation(
        "construction_left",
        "construction_left",
        "a construction xline through the hole centre left behind",
        tool_edit=_construction,
    ),
    Mutation(
        "layer_color",
        "layer_color",
        "the GEOMETRY layer recoloured green (ACI 3)",
        tool_edit=_layer_color,
    ),
    Mutation(
        "layer_lineweight_non_iso",
        "iso128",
        "the GEOMETRY layer given 0.30 mm, outside the ISO 128 series",
        tool_edit=_layer_lineweight,
    ),
    Mutation(
        "dim_overlap",
        "dim_overlap",
        "a second width dimension drawn on the first",
        tool_edit=_dim_overlap,
    ),
    Mutation(
        "pid_duplicate_tag",
        "pid_duplicate_tag",
        "a second instrument bubble tagged FIC-101",
        tool_edit=_duplicate_tag,
    ),
    Mutation(
        "pid_illegal_tag",
        "pid_illegal_tag",
        "FT-101's function letters retyped as FCI in the attribute",
        file_edit=_illegal_tag,
    ),
    Mutation(
        "pid_dangling_line",
        "pid_dangling_line",
        "FIC-101 moved 10 mm up after its signal line was drawn",
        tool_edit=_dangling,
    ),
)


# ── the run ──────────────────────────────────────────────────────────────────


def _apply_file_edit(path: Path, edit: FileEdit, refs: dict) -> None:
    """Hand-edit a scratch copy with ezdxf (never a client's file)."""
    import ezdxf

    doc = ezdxf.readfile(str(path))
    edit(doc, refs)
    doc.saveas(str(path))


async def _run(folder: Path) -> dict:
    folder.mkdir(parents=True, exist_ok=True)
    reference = folder / "reference.dxf"
    rows: list[dict] = []
    async with _served() as client:
        await _build_reference(client, reference)
        await _call(client, "drawing_open", {"path": str(reference)})
        baseline = await _critique(client)
        await _call(client, "document_close", {"name_or_path": str(reference), "discard": True})
        if baseline:
            raise RuntimeError(f"the reference drawing is not clean: {baseline}")
        refs = _references(reference)
        for mutation in MUTATIONS:
            copy = folder / f"{mutation.id}.dxf"
            shutil.copyfile(reference, copy)
            if mutation.file_edit is not None:
                _apply_file_edit(copy, mutation.file_edit, refs)
            await _call(client, "drawing_open", {"path": str(copy)})
            if mutation.tool_edit is not None:
                await mutation.tool_edit(client, refs)
            issues = await _critique(client)
            await _call(client, "document_close", {"name_or_path": str(copy), "discard": True})
            caught_by = sorted({issue["focus"] for issue in issues})
            codes = sorted(
                {
                    f"{issue['focus']}:{(issue.get('detail') or {}).get('code')}"
                    for issue in issues
                    if (issue.get("detail") or {}).get("code")
                }
            )
            rows.append(
                {
                    "id": mutation.id,
                    "expected_focus": mutation.expected_focus,
                    "description": mutation.description,
                    "caught_by": caught_by,
                    "caught": mutation.expected_focus in caught_by,
                    "issues": len(issues),
                    "codes": codes,
                }
            )
    by_focus: dict[str, dict[str, int]] = {}
    for row in rows:
        cell = by_focus.setdefault(row["expected_focus"], {"seeded": 0, "caught": 0})
        cell["seeded"] += 1
        cell["caught"] += int(row["caught"])
    seeded = len(rows)
    caught = sum(1 for row in rows if row["caught"])
    return {
        "schema": SCHEMA,
        "engine": "ezdxf",
        "reference": {
            "clean": True,
            "content": (
                "a 120 x 80 plate of four LINEs with a 30 mm hole on the ISO mech layers, "
                "dimensioned by dimension_auto; instruments FT-101 and FIC-101 joined by "
                "an electric signal line"
            ),
        },
        "mutations": rows,
        "by_focus": dict(sorted(by_focus.items())),
        "seeded": seeded,
        "caught": caught,
        "catch_rate": caught / seeded if seeded else 0.0,
        "missed": [row["id"] for row in rows if not row["caught"]],
    }


def run(folder) -> dict:
    """Build the reference, seed every mutation, and return the catch table."""
    return asyncio.run(_run(Path(folder)))


def comparable(report: dict) -> dict:
    """The report without the fields that vary between identical runs."""
    return {key: value for key, value in report.items() if key not in VOLATILE}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m benchmarks.mutations", description=__doc__)
    parser.add_argument("--out", type=Path, default=PUBLISHED, help="where to write the table")
    parser.add_argument(
        "--check",
        action="store_true",
        help="compare a fresh run with --out (the published table) and write nothing",
    )
    args = parser.parse_args(argv)
    os.environ.setdefault("LOG_LEVEL", "WARNING")
    os.environ.setdefault("ACCORECONSOLE_PATH", "off")
    import logging

    logging.disable(logging.WARNING)
    folder = Path(tempfile.mkdtemp(prefix="acadmcp-mutations-"))
    try:
        report = run(folder)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    if args.check:
        try:
            published = json.loads(args.out.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"cannot read {args.out}: {exc}", file=sys.stderr)
            return 1
        if comparable(published) != comparable(report):
            print(f"{args.out} differs from a fresh run:", file=sys.stderr)
            print(json.dumps(comparable(report), indent=2), file=sys.stderr)
            return 1
        print(f"{args.out.name}: {report['caught']} / {report['seeded']} caught - matches")
        return 0
    report = {"generated_at": datetime.now(UTC).isoformat(timespec="seconds"), **report}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {args.out}: {report['caught']} / {report['seeded']} caught")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
