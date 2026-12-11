"""Which entities are parts, and what travels with each: read off an ezdxf document.

A part is a closed outline in model space - a closed LWPOLYLINE / POLYLINE
(bulge arcs included), a CIRCLE, a full ELLIPSE, a closed SPLINE - or a block
reference (INSERT), whose outline is the closed contours inside its block, or
their convex hull when it has none. A closed outline lying inside a bigger one
is not a part but a hole of it; every other entity whose box lies inside a
part's box with its centre inside the outline (holes drawn as circles, marking
text, bend lines) travels with that part. Whatever lies outside every part
stays where it is and is only counted.

Earlier results are never re-read as parts: entities on the ``NEST_*`` layers
and everything inside an existing ``NEST_SHEET`` frame are skipped.
"""

from __future__ import annotations

import fnmatch
import math
from dataclasses import dataclass, field

import numpy as np
from ezdxf import bbox as ezbbox
from ezdxf import path as ezpath

from engineering.errors import InvalidArgsError
from engineering.nesting.geometry import convex_hull, points_in_polygon, polygon_area

__all__ = ["SHEET_LAYER", "LABEL_LAYER", "Detection", "Part", "detect_parts", "outline_of"]

SHEET_LAYER = "NEST_SHEET"
LABEL_LAYER = "NEST_LABEL"
_OWN_LAYERS = {SHEET_LAYER.upper(), LABEL_LAYER.upper()}

_OUTLINE_TYPES = {"LWPOLYLINE", "POLYLINE", "CIRCLE", "ELLIPSE", "SPLINE", "INSERT"}


@dataclass
class Part:
    handle: str
    kind: str
    layer: str
    outline: np.ndarray  # WCS, the outer contour, flattened
    area: float
    polys: list = field(
        default_factory=list
    )  # every outline the spacing applies to (outline first)
    members: list = field(default_factory=list)  # handles moved with the part, the outline first
    hull: bool = False  # INSERT without a closed contour: its convex hull stands in


@dataclass
class Detection:
    parts: list
    omitted: list
    ignored: int
    extents: tuple | None  # model-space content, (xmin, ymin, xmax, ymax)
    skipped_layout: int  # entities of earlier nesting results


def _flat(path, tol: float) -> np.ndarray | None:
    """A closed path flattened to an (n, 2) outline; None when it is not flat in XY."""
    points = list(path.flattening(distance=tol))
    if len(points) < 3:
        return None
    z = [p.z for p in points]
    if max(z) - min(z) > 1e-6:
        return None
    out = np.array([(p.x, p.y) for p in points], dtype=float)
    if np.hypot(*(out[0] - out[-1])) <= tol:
        out = out[:-1]
    keep = np.ones(len(out), dtype=bool)
    keep[1:] = np.hypot(*np.diff(out, axis=0).T) > 1e-9
    out = out[keep]
    return out if len(out) >= 3 else None


def _is_closed(entity) -> bool:
    kind = entity.dxftype()
    if kind == "CIRCLE":
        return True
    if kind == "LWPOLYLINE":
        if entity.closed:
            return True
        pts = entity.get_points("xy")
        return len(pts) > 2 and math.dist(pts[0], pts[-1]) < 1e-9
    if kind == "POLYLINE":
        if not entity.is_2d_polyline:
            return False
        if entity.is_closed:
            return True
        vs = list(entity.vertices)
        return len(vs) > 2 and (vs[0].dxf.location - vs[-1].dxf.location).magnitude < 1e-9
    if kind == "ELLIPSE":
        span = (entity.dxf.end_param - entity.dxf.start_param) % math.tau
        return span < 1e-9 or abs(span - math.tau) < 1e-9
    if kind == "SPLINE":
        if entity.closed:
            return True
        cps = entity.control_points
        return len(cps) > 2 and (cps[0] - cps[-1]).magnitude < 1e-9
    return False


def outline_of(entity, tol: float) -> tuple[np.ndarray | None, list, bool, str | None]:
    """``(outer outline, every outline, hull, refusal reason)`` of a candidate entity."""
    kind = entity.dxftype()
    if kind == "INSERT":
        if int(entity.dxf.get("row_count", 1)) * int(entity.dxf.get("column_count", 1)) > 1:
            return None, [], False, "a MINSERT array: explode it to nest its parts"
        closed: list[np.ndarray] = []
        loose: list[np.ndarray] = []
        stack = [entity]
        depth = 0
        while stack and depth < 8:
            nxt = []
            for ins in stack:
                for sub in ins.virtual_entities():
                    if sub.dxftype() == "INSERT":
                        nxt.append(sub)
                        continue
                    try:
                        p = ezpath.make_path(sub)
                    except Exception:  # noqa: BLE001 - text, points: no outline
                        continue
                    flat = _flat(p, tol) if _is_closed(sub) else None
                    if flat is not None:
                        closed.append(flat)
                    else:
                        pts = [(v.x, v.y) for v in p.flattening(distance=tol)]
                        if pts:
                            loose.append(np.array(pts, dtype=float))
            stack, depth = nxt, depth + 1
        if closed:
            closed.sort(key=polygon_area, reverse=True)
            # only the closed contours not inside the largest matter for spacing
            return closed[0], closed, False, None
        if loose:
            hull = convex_hull(np.vstack(loose))
            if len(hull) >= 3 and polygon_area(hull) > 0:
                return hull, [hull], True, None
        return None, [], False, "a block with no outline to nest"
    if not _is_closed(entity):
        return None, [], False, None
    try:
        flat = _flat(ezpath.make_path(entity), tol)
    except Exception as exc:  # noqa: BLE001 - reported per entity
        return None, [], False, f"its outline could not be read ({type(exc).__name__})"
    if flat is None:
        return None, [], False, "not flat in the XY plane"
    if polygon_area(flat) <= tol * tol:
        return None, [], False, "a closed outline with no area"
    return flat, [flat], False, None


def _box(entity):
    try:
        ext = ezbbox.extents([entity], fast=True)
    except Exception:  # noqa: BLE001 - an entity ezdxf cannot measure has no box
        return None
    if not ext.has_data:
        return None
    return (ext.extmin.x, ext.extmin.y, ext.extmax.x, ext.extmax.y)


def _inside_box(inner, outer, slack: float) -> bool:
    return (
        inner[0] >= outer[0] - slack
        and inner[1] >= outer[1] - slack
        and inner[2] <= outer[2] + slack
        and inner[3] <= outer[3] + slack
    )


def detect_parts(
    doc, *, handles: list[str] | None = None, layer: str | None = None, tol: float = 0.05
) -> Detection:
    """The parts of model space (see the module docstring); nothing is modified."""
    msp = doc.modelspace()
    entities = list(msp)
    boxes = {e.dxf.handle: _box(e) for e in entities}
    frames = []
    for e in entities:
        if e.dxf.get("layer", "0").upper() == SHEET_LAYER and e.dxftype() == "LWPOLYLINE":
            b = boxes.get(e.dxf.handle)
            if b is not None:
                frames.append(b)
    extents = None
    for b in boxes.values():
        if b is None:
            continue
        extents = (
            b
            if extents is None
            else (
                min(extents[0], b[0]),
                min(extents[1], b[1]),
                max(extents[2], b[2]),
                max(extents[3], b[3]),
            )
        )
    wanted = {str(h).upper() for h in handles} if handles else None
    pattern = layer.upper() if layer else None
    usable: list = []
    skipped = 0
    for e in entities:
        b = boxes.get(e.dxf.handle)
        if e.dxf.get("layer", "0").upper() in _OWN_LAYERS or (
            b is not None and any(_inside_box(b, f, 1e-6) for f in frames)
        ):
            skipped += 1
            continue
        usable.append(e)
    by_handle = {e.dxf.handle.upper(): e for e in usable}
    if wanted:
        missing = sorted(h for h in wanted if h not in by_handle)
        if missing:
            raise InvalidArgsError(
                f"invalid_args: handles: {', '.join(missing)} name no entity of model space outside an "
                "earlier nesting result."
            )
    omitted: list[dict] = []
    candidates: list[Part] = []
    for e in usable:
        handle = e.dxf.handle
        kind = e.dxftype()
        if kind not in _OUTLINE_TYPES:
            if wanted and handle.upper() in wanted:
                raise InvalidArgsError(
                    f"invalid_args: handles: {handle} is a {kind}, not a closed outline or a block reference."
                )
            continue
        if wanted is not None and handle.upper() not in wanted:
            continue
        if pattern and not fnmatch.fnmatchcase(e.dxf.get("layer", "0").upper(), pattern):
            continue
        outer, polys, hull, reason = outline_of(e, tol)
        if outer is None:
            if reason is not None:
                omitted.append({"handle": handle, "type": kind, "reason": reason})
            elif wanted:
                raise InvalidArgsError(
                    f"invalid_args: handles: {handle} is an open {kind}, not a closed outline."
                )
            continue
        candidates.append(
            Part(
                handle,
                kind,
                e.dxf.get("layer", "0"),
                outer,
                polygon_area(outer),
                polys,
                [handle],
                hull,
            )
        )
    candidates.sort(key=lambda p: p.area, reverse=True)
    parts: list[Part] = []
    pboxes: list = []
    for c in candidates:
        cbox = (*c.outline.min(axis=0), *c.outline.max(axis=0))
        host = None
        for part, pbox in zip(parts, pboxes, strict=True):
            if (
                _inside_box(cbox, pbox, tol)
                and points_in_polygon(c.outline[:, 0], c.outline[:, 1], part.outline).all()
            ):
                host = part
                break
        if host is None:
            parts.append(c)
            pboxes.append(cbox)
        else:
            host.members.extend(c.members)
    taken = {h for p in parts for h in p.members}
    ignored = 0
    for e in usable:
        handle = e.dxf.handle
        if handle in taken:
            continue
        b = boxes.get(handle)
        host = None
        if b is not None:
            cx, cy = (b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0
            for part, pbox in zip(parts, pboxes, strict=True):
                if (
                    _inside_box(b, pbox, tol)
                    and points_in_polygon(np.array([cx]), np.array([cy]), part.outline)[0]
                ):
                    host = part
                    break
        if host is None:
            ignored += 1
        else:
            host.members.append(handle)
    return Detection(parts, omitted, ignored, extents, skipped)
