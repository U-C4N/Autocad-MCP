"""``nest_parts``: lay the drawing's parts out on stock sheets with the least scrap.

Through generic contract members only, so both engines run it: the drawing is
read once (the headless document, or the live one's DXF export), the layout is
searched off the event loop, and the result is written inside one transaction
as copies of the source entities - copied, then turned about their new
position, so every part keeps its exact size and shape - beside sheet frames
and labels on ``NEST_SHEET`` / ``NEST_LABEL``. The sources are never moved.

Before the transaction commits, the written layout is read back off the
drawing and measured: each copy's area against its source's, every gap
between two parts of a sheet against the spacing, every outline against the
sheet margin. A layout that fails its own check is rolled back and refused.
"""

from __future__ import annotations

import asyncio
import math
import shutil
from dataclasses import dataclass

import ezdxf
import numpy as np

from engineering.errors import InvalidArgsError
from engineering.nesting.geometry import (
    congruent_angle,
    polygon_area,
    polygon_distance,
    rotate,
)
from engineering.nesting.packer import EFFORT, Packing, Shape, pack
from engineering.nesting.parts import LABEL_LAYER, SHEET_LAYER, Detection, detect_parts, outline_of

__all__ = ["nest_parts", "summarize_text"]

#: $INSUNITS -> metres per drawing unit, for the areas in m2
_UNIT_METRES = {1: 0.0254, 2: 0.3048, 4: 0.001, 5: 0.01, 6: 1.0, 14: 0.1}
_UNIT_NAMES = {0: "unitless", 1: "in", 2: "ft", 4: "mm", 5: "cm", 6: "m", 14: "dm"}

MAX_INSTANCES = 2000

#: the words written on the drawing, in English; ``labels`` replaces any of them
#: with the caller's own (any language), the numbers are written as they are
LABELS = {
    "sheet": "SHEET",
    "size": "SIZE",
    "parts": "PARTS",
    "part_area": "PART AREA",
    "used": "USED",
    "fill": "FILL",
    "scrap": "SCRAP",
    "offcut": "OFFCUT",
    "summary": "NESTING SUMMARY",
    "sheets": "SHEETS",
    "min_sheets": "MIN. SHEETS",
    "utilization": "UTILIZATION",
    "spacing_margin": "SPACING / MARGIN",
    "rotation": "ROTATION",
}


def _number(name: str, value, *, low: float | None = None, positive: bool = False) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError) as exc:
        raise InvalidArgsError(f"invalid_args: {name}: expected a number, got {value!r}.") from exc
    if not math.isfinite(out):
        raise InvalidArgsError(f"invalid_args: {name}: expected a finite number, got {value!r}.")
    if positive and out <= 0:
        raise InvalidArgsError(f"invalid_args: {name}: must be greater than 0, got {out:g}.")
    if low is not None and out < low:
        raise InvalidArgsError(f"invalid_args: {name}: must be at least {low:g}, got {out:g}.")
    return out


def _angles(step: float) -> tuple[float, ...]:
    if step == 0:
        return (0.0,)
    if step < 1 or step > 360 or abs(360.0 / step - round(360.0 / step)) > 1e-9:
        raise InvalidArgsError(
            f"invalid_args: rotation_step: {step:g} does not divide 360 into whole steps; use 0 (no "
            "rotation), 90, 180, 45, 30, 15, ..."
        )
    return tuple(float(i * step) for i in range(int(round(360.0 / step))))


async def _read(backend, fn):
    """``fn(doc)`` on the current drawing, read only."""
    if getattr(backend, "name", "") == "com":
        from engineering.understand.snapshot import _com_export

        written, folder, _source = await backend._run(_com_export, backend, None)
        try:
            return await asyncio.to_thread(lambda: fn(ezdxf.readfile(written)))
        finally:
            shutil.rmtree(folder, ignore_errors=True)
    return await backend._async(lambda: fn(backend._doc), readonly=True)


@dataclass
class _Plan:
    detection: Detection
    insunits: int
    shapes: list
    instances: list  # Shape per copy
    owners: list  # (part index, type angle) per copy


def _plan(doc, *, handles, layer, tol, angles, quantity, quantities) -> _Plan:
    detection = detect_parts(doc, handles=handles, layer=layer, tol=tol)
    insunits = int(doc.header.get("$INSUNITS", 0) or 0)
    shapes: list[Shape] = []
    part_shape: list[tuple[Shape, float]] = []
    for part in detection.parts:
        local = [p - part.outline.min(axis=0) for p in part.polys]
        found = None
        for shape in shapes:
            if len(shape.polys) != len(local):
                continue
            turn = congruent_angle(shape.polys[0], local[0], angles, tol=max(tol, 1e-3))
            if turn is not None:
                found = (shape, turn)
                break
        if found is None:
            shape = Shape(len(shapes), local, part.area, angles)
            shapes.append(shape)
            found = (shape, 0.0)
        part_shape.append(found)
    known = {p.handle.upper(): i for i, p in enumerate(detection.parts)}
    counts = [quantity] * len(detection.parts)
    for handle, count in (quantities or {}).items():
        index = known.get(str(handle).upper())
        if index is None:
            raise InvalidArgsError(
                f"invalid_args: quantities: {handle} is not one of the parts found "
                f"({', '.join(sorted(known)) or 'none'})."
            )
        counts[index] = int(count)
    instances, owners = [], []
    for index, (shape, turn) in enumerate(part_shape):
        for _ in range(counts[index]):
            instances.append(shape)
            owners.append((index, turn))
    return _Plan(detection, insunits, shapes, instances, owners)


def _fits(outline, angles, usable_w, usable_h) -> bool:
    for angle in angles:
        turned = rotate(outline, angle)
        span = turned.max(axis=0) - turned.min(axis=0)
        if span[0] <= usable_w and span[1] <= usable_h:
            return True
    return False


def _sheet_origins(n, origin, extents, width, height):
    gap = 0.1 * max(width, height)
    if origin is not None:
        ox, oy = origin
    elif extents is not None:
        ox, oy = extents[2] + gap, extents[3] - height
    else:
        ox, oy = 0.0, 0.0
    return [(ox, oy - s * (height + gap)) for s in range(n)]


def _transform(part, turn: float, placement, sheet_origin):
    """(alpha, q): copy the part's entities by q, then turn them by alpha about q."""
    alpha = (placement.angle - turn) % 360.0
    turned = rotate(part.outline, alpha)
    low = turned.min(axis=0)
    qx = sheet_origin[0] + placement.x - float(low[0])
    qy = sheet_origin[1] + placement.y - float(low[1])
    return alpha, (qx, qy)


def _sheet_stats(plan: _Plan, packing: Packing, width, height, spacing) -> list[dict]:
    """Per sheet: parts, their area, the size used and the offcut.

    Every sheet is used whole but the last, which is used up to one spacing
    past its last part; the rest of it is an offcut that goes back to stock,
    so its fill and scrap are of the used length.
    """
    long_x = width >= height
    full = width if long_x else height
    across = height if long_x else width
    stats = []
    for index, sheet in enumerate(packing.sheets):
        area = sum(plan.instances[p.instance].area for p in sheet)
        length = full
        if index == len(packing.sheets) - 1:
            length = min(packing.used_length + spacing, full)
        used = (length, across) if long_x else (across, length)
        offcut = None
        if full - length > 0:
            offcut = (full - length, across) if long_x else (across, full - length)
        fill = 100 * area / (length * across) if length > 0 else 0.0
        stats.append(
            {
                "parts": len(sheet),
                "area": area,
                "used": used,
                "offcut": offcut,
                "fill_pct": round(fill, 1),
                "scrap_pct": round(100 - fill, 1),
            }
        )
    return stats


def _summary(plan: _Plan, packing: Packing, width, height, margin, spacing, scale):
    sheet_area = width * height
    by_sheet = []
    for sheet in packing.sheets:
        area = sum(plan.instances[p.instance].area for p in sheet)
        by_sheet.append(area)
    total = sum(by_sheet)
    n = len(packing.sheets)
    long_x = width >= height
    across = height if long_x else width
    used_last = min(packing.used_length + spacing, width if long_x else height)
    consumed = (n - 1) * sheet_area + used_last * across if n else 0.0
    to_m2 = (scale * scale) if scale else None
    usable = (width - 2 * margin) * (height - 2 * margin)
    out = {
        "sheets_used": n,
        "sheets_lower_bound": max(1, math.ceil(total / usable)) if total else 0,
        "utilization": {
            "overall_pct": round(100 * total / (n * sheet_area), 1) if n else 0.0,
            "consumed_pct": round(100 * total / consumed, 1) if consumed else 0.0,
            "by_sheet_pct": [round(100 * a / sheet_area, 1) for a in by_sheet],
        },
        "scrap_by_sheet_pct": [
            row["scrap_pct"] for row in _sheet_stats(plan, packing, width, height, spacing)
        ],
    }
    offcut_len = (width if long_x else height) - used_last
    if n and offcut_len > 0:
        size = (
            [round(offcut_len, 1), round(across, 1)]
            if long_x
            else [round(across, 1), round(offcut_len, 1)]
        )
        out["offcut"] = {"sheet": n, "size": size}
    scrap = consumed - total
    if to_m2:
        out["parts_area_m2"] = round(total * to_m2, 4)
        out["scrap_m2"] = round(scrap * to_m2, 4)
        if "offcut" in out:
            out["offcut"]["area_m2"] = round(offcut_len * across * to_m2, 4)
    else:
        out["parts_area"] = round(total, 3)
        out["scrap_area"] = round(scrap, 3)
    out["scrap_pct"] = round(100 * scrap / consumed, 1) if consumed else 0.0
    return out


def _length(value: float) -> str:
    rounded = round(value)
    return str(int(rounded)) if abs(value - rounded) < 1e-6 else f"{value:.1f}"


def _size(dims) -> str:
    return f"{_length(dims[0])} x {_length(dims[1])}"


def _pct(value: float) -> str:
    return f"{value:.1f} %"


def _area(value: float, scale) -> str:
    return f"{value * scale * scale:.3f} m²" if scale else f"{value:.0f}"


def _labels(labels) -> dict[str, str]:
    """The default words with the caller's replacements; an unknown key is refused."""
    words = dict(LABELS)
    if labels is None:
        return words
    if not isinstance(labels, dict):
        raise InvalidArgsError(f"invalid_args: labels: expected an object, got {labels!r}.")
    for key, word in labels.items():
        if key not in LABELS:
            raise InvalidArgsError(
                f"invalid_args: labels: unknown key {key!r}; keys are {', '.join(LABELS)}."
            )
        if not isinstance(word, str) or not word.strip() or len(word) > 60:
            raise InvalidArgsError(
                f"invalid_args: labels[{key!r}]: a word of 1-60 characters, got {word!r}."
            )
        words[key] = word.strip()
    return words


def _columns(rows, title: str, text_height: float) -> list[float]:
    """Column widths that hold their longest text on one line."""
    widths = [
        max(len(str(row[c])) for row in rows) * 0.75 * text_height + 1.5 * text_height
        for c in range(2)
    ]
    need = len(title) * 0.75 * text_height + 1.5 * text_height
    if sum(widths) < need:
        widths[1] += need - sum(widths)
    return widths


def _title_blocks(result, stats, *, width, height, spacing, margin, scale, words):
    """(label text, title, rows) per sheet, and (title, rows) of the summary."""
    n = len(stats)
    sheets = []
    for i, row in enumerate(stats):
        label = (
            f"{words['sheet']} {i + 1}/{n}  {_size((width, height))}  "
            f"{words['parts']} {row['parts']}  {words['fill']} {_pct(row['fill_pct'])}  "
            f"{words['scrap']} {_pct(row['scrap_pct'])}"
        )
        rows = [
            [words["size"], _size((width, height))],
            [words["parts"], str(row["parts"])],
            [words["part_area"], _area(row["area"], scale)],
        ]
        if row["offcut"] is not None:
            label += f"  {words['offcut']} {_size(row['offcut'])}"
            rows.append([words["used"], _size(row["used"])])
        rows += [
            [words["fill"], _pct(row["fill_pct"])],
            [words["scrap"], _pct(row["scrap_pct"])],
        ]
        if row["offcut"] is not None:
            rows.append([words["offcut"], _size(row["offcut"])])
        sheets.append((label, f"{words['sheet']} {i + 1}/{n}", rows))
    total = sum(row["area"] for row in stats)
    summary = [
        [words["sheets"], str(n)],
        [words["min_sheets"], str(result["sheets_lower_bound"])],
        [words["parts"], str(result["parts"]["nested"])],
        [words["part_area"], _area(total, scale)],
        [words["utilization"], _pct(result["utilization"]["consumed_pct"])],
        [words["scrap"], _pct(result["scrap_pct"])],
    ]
    if result.get("offcut"):
        summary.append([words["offcut"], _size(result["offcut"]["size"])])
    summary += [
        [words["spacing_margin"], f"{_length(spacing)} / {_length(margin)}"],
        [words["rotation"], f"{_length(result['sheet']['rotation_step'])}°"],
    ]
    return sheets, (words["summary"], summary)


async def _ensure_layer(backend, name: str, color: int) -> None:
    if name.lower() in {layer.name.lower() for layer in await backend.layer_list()}:
        return
    await backend.layer_create(name=name, color=color)


def _measure(doc, written, sheets, *, width, height, margin, spacing, tol):
    """Read the written copies back and measure them (module docstring)."""
    rows = []
    worst_gap = math.inf
    worst_area = 0.0
    outside: list[str] = []
    for handle, source_area, sheet_no in written:
        entity = doc.entitydb.get(handle)
        if entity is None:
            raise ValueError(f"the copy {handle} is missing from the drawing it was written to")
        outer, _polys, _hull, _reason = outline_of(entity, tol)
        if outer is None:
            raise ValueError(f"the copy {handle} has no closed outline any more")
        delta = abs(polygon_area(outer) - source_area)
        worst_area = max(worst_area, delta / max(source_area, 1e-12))
        ox, oy = sheets[sheet_no]
        lo, hi = outer.min(axis=0), outer.max(axis=0)
        slack = 2 * tol + 1e-6
        if (
            lo[0] < ox + margin - slack
            or lo[1] < oy + margin - slack
            or hi[0] > ox + width - margin + slack
            or hi[1] > oy + height - margin + slack
        ):
            outside.append(handle)
        rows.append((sheet_no, outer, lo, hi))
    # the exact smallest gap per sheet: pairs in order of their boxes' distance,
    # which bounds the outlines' distance from below, so the walk stops early
    for sheet_no in {row[0] for row in rows}:
        mine = [row for row in rows if row[0] == sheet_no]
        pairs = []
        for a in range(len(mine)):
            for b in range(a + 1, len(mine)):
                _, _, la, ha = mine[a]
                _, _, lb, hb = mine[b]
                apart = np.maximum(np.maximum(la - hb, lb - ha), 0.0)
                pairs.append((float(np.hypot(*apart)), a, b))
        pairs.sort()
        for bound, a, b in pairs:
            if bound >= worst_gap:
                break
            worst_gap = min(worst_gap, polygon_distance(mine[a][1], mine[b][1]))
    return {
        "min_gap": None if worst_gap == math.inf else round(worst_gap, 3),
        "spacing_ok": worst_gap >= spacing - 2 * tol - 1e-6,
        "inside_margin": not outside,
        "outside": outside[:10],
        "dimensions_preserved": worst_area <= 1e-6,
        "max_area_delta_pct": round(100 * worst_area, 8),
        "measured_on": "the copies read back off the drawing",
    }


async def nest_parts(
    backend,
    *,
    sheet_width: float = 3000.0,
    sheet_height: float = 1500.0,
    spacing: float = 5.0,
    margin: float = 10.0,
    rotation_step: float = 90.0,
    handles: list[str] | None = None,
    layer: str | None = None,
    quantity: int = 1,
    quantities: dict | None = None,
    max_sheets: int | None = None,
    origin: list[float] | None = None,
    effort: str = "normal",
    labels: dict | None = None,
    dry_run: bool = False,
) -> dict:
    width = _number("sheet_width", sheet_width, positive=True)
    height = _number("sheet_height", sheet_height, positive=True)
    spacing = _number("spacing", spacing, low=0.0)
    margin = _number("margin", margin, low=0.0)
    if 2 * margin >= min(width, height):
        raise InvalidArgsError(
            f"invalid_args: margin: {margin:g} on each side leaves no usable area on a "
            f"{width:g} x {height:g} sheet."
        )
    angles = _angles(_number("rotation_step", rotation_step, low=0.0))
    if effort not in EFFORT:
        raise InvalidArgsError(f"invalid_args: effort: one of {', '.join(EFFORT)}, got {effort!r}.")
    words = _labels(labels)
    quantity = int(_number("quantity", quantity, low=1))
    for handle, count in (quantities or {}).items():
        _number(f"quantities[{handle}]", count, low=0)
    if max_sheets is not None:
        max_sheets = int(_number("max_sheets", max_sheets, low=1))
    if origin is not None:
        if not isinstance(origin, (list, tuple)) or len(origin) != 2:
            raise InvalidArgsError(f"invalid_args: origin: expected [x, y], got {origin!r}.")
        origin = (_number("origin[0]", origin[0]), _number("origin[1]", origin[1]))
    # the flattening tolerance follows the sheet: 0.05 drawing units on a 3 m sheet
    tol = max(1e-4, min(0.05, 1e-5 * math.hypot(width, height)))

    plan = await _read(
        backend,
        lambda doc: _plan(
            doc,
            handles=handles,
            layer=layer,
            tol=tol,
            angles=angles,
            quantity=quantity,
            quantities=quantities,
        ),
    )
    detection = plan.detection
    if not detection.parts:
        raise ValueError(
            "nest_parts: no closed outline to nest in model space"
            + (f" on layer {layer!r}" if layer else "")
            + " - a part is a closed polyline, circle, ellipse, closed spline or block "
            "reference; join open lines and arcs into a closed polyline first (PEDIT / JOIN)."
        )
    if not plan.instances:
        raise ValueError("nest_parts: every quantity is 0; nothing to nest.")
    if len(plan.instances) > MAX_INSTANCES:
        raise ValueError(
            f"nest_parts: {len(plan.instances)} copies asked for; at most {MAX_INSTANCES} per call."
        )
    r = spacing / 2.0 + 2 * tol
    packing, search = await asyncio.to_thread(
        pack,
        plan.instances,
        width=width,
        height=height,
        margin=margin,
        r=r,
        effort=effort,
        max_sheets=max_sheets,
    )
    scale = _UNIT_METRES.get(plan.insunits)
    result: dict = {
        "ok": True,
        "dry_run": bool(dry_run),
        "units": _UNIT_NAMES.get(plan.insunits, str(plan.insunits)),
        "sheet": {
            "width": width,
            "height": height,
            "margin": margin,
            "spacing": spacing,
            "rotation_step": float(rotation_step),
        },
        "parts": {
            "found": len(detection.parts),
            "shapes": len(plan.shapes),
            "copies": len(plan.instances),
            "nested": len(plan.instances) - len(packing.unplaced),
            "moved_with_parts": sum(len(p.members) - 1 for p in detection.parts),
            "ignored_entities": detection.ignored,
        },
        **_summary(plan, packing, width, height, margin, spacing, scale),
    }
    omitted = list(detection.omitted)
    for index in packing.unplaced:
        part = detection.parts[plan.owners[index][0]]
        span = part.outline.max(axis=0) - part.outline.min(axis=0)
        reason = (
            f"no room left within max_sheets={max_sheets}"
            if _fits(part.outline, angles, width - 2 * margin, height - 2 * margin)
            else "larger than the sheet's usable area in every allowed rotation"
        )
        omitted.append(
            {
                "handle": part.handle,
                "size": [round(float(span[0]), 2), round(float(span[1]), 2)],
                "reason": reason,
            }
        )
    result["omitted"] = omitted
    result["search"] = search
    origins = _sheet_origins(len(packing.sheets), origin, detection.extents, width, height)
    placements = []
    for sheet_no, sheet in enumerate(packing.sheets):
        for p in sheet:
            part_index, turn = plan.owners[p.instance]
            part = detection.parts[part_index]
            alpha, q = _transform(part, turn, p, origins[sheet_no])
            placements.append((sheet_no, p, part, alpha, q))
    rows = [
        {
            "part": part.handle,
            "sheet": sheet_no + 1,
            "rotation": round(alpha, 6),
            "at": [round(origins[sheet_no][0] + p.x, 3), round(origins[sheet_no][1] + p.y, 3)],
        }
        for sheet_no, p, part, alpha, q in placements
    ]
    if dry_run:
        result["sheets"] = [
            {
                "sheet": s + 1,
                "origin": [round(o[0], 3), round(o[1], 3)],
                "parts": len(packing.sheets[s]),
            }
            for s, o in enumerate(origins)
        ]
        result["placements"] = rows
        return result

    from engineering.mech.draw import guarded_transaction

    stats = _sheet_stats(plan, packing, width, height, spacing)
    blocks, (summary_title, summary_rows) = _title_blocks(
        result,
        stats,
        width=width,
        height=height,
        spacing=spacing,
        margin=margin,
        scale=scale,
        words=words,
    )
    text_height = max(height / 60.0, 1e-3)
    beside = 4 * text_height

    async def job():
        await _ensure_layer(backend, SHEET_LAYER, 30)
        await _ensure_layer(backend, LABEL_LAYER, 7)
        sheets_out = []
        for s, (ox, oy) in enumerate(origins):
            frame = await backend.entity_create_polyline(
                [[ox, oy], [ox + width, oy], [ox + width, oy + height], [ox, oy + height]],
                closed=True,
                layer=SHEET_LAYER,
            )
            text, title, rows_s = blocks[s]
            label = await backend.entity_create_text(
                text, ox, oy + height + text_height, height=text_height, layer=LABEL_LAYER
            )
            columns = _columns(rows_s, title, text_height)
            table = await backend.entity_create_table(
                ox + width + beside,
                oy + height,
                rows_s,
                column_widths=columns,
                row_height=2 * text_height,
                text_height=text_height,
                title=title,
                layer=LABEL_LAYER,
            )
            sheets_out.append(
                {
                    "sheet": s + 1,
                    "origin": [round(ox, 3), round(oy, 3)],
                    "frame": frame.handle,
                    "label": label.handle,
                    "title_block": table.handle,
                    "parts": len(packing.sheets[s]),
                    "fill_pct": stats[s]["fill_pct"],
                    "scrap_pct": stats[s]["scrap_pct"],
                }
            )
            if s == 0:
                summary_x = ox + width + beside + sum(columns) + beside
                summary_y = oy + height
        summary = await backend.entity_create_table(
            summary_x,
            summary_y,
            summary_rows,
            column_widths=_columns(summary_rows, summary_title, text_height),
            row_height=2 * text_height,
            text_height=text_height,
            title=summary_title,
            layer=LABEL_LAYER,
        )
        written = []
        created = 3 * len(origins) + 1
        for row, (sheet_no, _p, part, alpha, q) in zip(rows, placements, strict=True):
            copies = []
            for handle in part.members:
                info = await backend.entity_copy(handle, q[0], q[1])
                if alpha:
                    await backend.entity_rotate(info.handle, q[0], q[1], alpha)
                copies.append(info.handle)
            created += len(copies)
            row["handles"] = copies
            written.append((copies[0], part.area, sheet_no))
        check = await _read(
            backend,
            lambda doc: _measure(
                doc,
                written,
                origins,
                width=width,
                height=height,
                margin=margin,
                spacing=spacing,
                tol=tol,
            ),
        )
        if not (check["spacing_ok"] and check["inside_margin"] and check["dimensions_preserved"]):
            raise ValueError(f"nest_parts: the written layout failed its own check: {check}")
        return sheets_out, summary.handle, check, created

    sheets_out, summary_handle, check, created = await guarded_transaction(
        backend, job, what="nest_parts", done="written"
    )
    result["sheets"] = sheets_out
    result["summary_block"] = summary_handle
    result["placements"] = rows
    result["check"] = check
    result["created"] = created
    return result


def summarize_text(result: dict) -> str:
    """One line for ``ctx.info``."""
    util = result.get("utilization", {})
    return (
        f"nest_parts: {result['parts']['nested']}/{result['parts']['copies']} parts on "
        f"{result['sheets_used']} sheet(s), {util.get('overall_pct')} % overall"
    )
