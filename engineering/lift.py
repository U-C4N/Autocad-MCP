"""Lift foreign geometry into this server's models without moving it (AC8).

A plan drawn as plain LINEs, or a P&ID whose symbols are foreign blocks with a
TAG attribute, carries none of the records our readers trust. ``lift_to_model``
writes those records onto the entities that are already there:

* ``kind="walls"`` pairs parallel LINEs into wall candidates - parallel within
  ``PARALLEL_TOL_DEG``, overlapping along their direction by at least half the
  shorter line, ``[thickness_min, thickness_max]`` apart - greedily, closest
  pair first. Applying moves both lines of each pair onto the architectural
  wall layer (``ARCH_ROLE_LAYER["wall"]``, created first when missing) and
  writes one ``ACADMCP_ARCH`` wall record - centre-justified, the measured
  spacing as its thickness, the caller's material - onto both, the form
  ``engineering/arch/model.py`` decodes. Every LINE that is not paired is
  listed in ``omitted`` with the reason.
* ``kind="pid_symbols"`` writes an ``ACADMCP_PID`` symbol payload marked
  ``lifted`` onto each INSERT whose tag attribute parses as an ISA-5.1
  instrument tag (or an equipment tag of the default prefix map). The P&ID
  reader reports such a node as ``heuristic`` at 0.6 with ``lifted: true``:
  a parse persisted is still a parse, so the record never raises a confidence.

Nothing is added, deleted or moved: lifting changes only layers and XDATA, so
every handle and every coordinate survives. Only generic backend contract
methods are used (``entity_list``, ``entity_get_xdata`` / ``entity_set_xdata``,
``entity_set_properties``, ``layer_list`` / ``layer_create``,
``block_get_attributes``, the transaction trio), so both engines lift.

DECLARED, not standard: the 0.5 degree parallel tolerance, the half-overlap
rule and the default 50-500 mm thickness range are this module's heuristics.
The axis of a candidate runs midway between the two lines, from the mean of
their start projections to the mean of their end projections - for a mitred
corner (inner line short, outer line long by the same amount) that is the
wall's centre line to the corner point.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from backends.base import AutoCADBackend

__all__ = [
    "KINDS",
    "LATER_KINDS",
    "PARALLEL_TOL_DEG",
    "lift_to_model",
    "pair_walls",
]

KINDS: tuple[str, ...] = ("walls", "pid_symbols")
#: Named in the refusal so a caller knows the kind is planned, not misspelt.
LATER_KINDS: tuple[str, ...] = ("holes",)
PARALLEL_TOL_DEG = 0.5
#: The overlap along the shared direction, as a share of the shorter line.
MIN_OVERLAP_SHARE = 0.5
LINE_TYPES = frozenset({"LINE"})
INSERT_TYPES = frozenset({"INSERT", "BLOCKREFERENCE"})
_ROUND = 6


class LiftArgsError(ValueError):
    """An argument the lift refuses before anything is read or written."""


# -- pure geometry ---------------------------------------------------------------


def _unit(x1: float, y1: float, x2: float, y2: float) -> tuple[float, float] | None:
    """The line's direction, canonical (x > 0, or x == 0 and y > 0); None when degenerate."""
    dx, dy = x2 - x1, y2 - y1
    length = math.hypot(dx, dy)
    if length <= 1e-9:
        return None
    ux, uy = dx / length, dy / length
    if ux < -1e-12 or (abs(ux) <= 1e-12 and uy < 0.0):
        ux, uy = -ux, -uy
    return ux, uy


def _angle_between(u, v) -> float:
    """The angle between two undirected directions, degrees in [0, 90]."""
    dot = abs(u[0] * v[0] + u[1] * v[1])
    return math.degrees(math.acos(min(1.0, dot)))


def _frame(seg, u) -> tuple[float, float, float]:
    """``(s0, s1, c)``: the segment's extent along ``u`` and its mean offset along the normal."""
    (x1, y1), (x2, y2) = seg
    nx, ny = -u[1], u[0]
    a = x1 * u[0] + y1 * u[1]
    b = x2 * u[0] + y2 * u[1]
    c = ((x1 + x2) * nx + (y1 + y2) * ny) / 2.0
    return min(a, b), max(a, b), c


def _handle_key(handle: str):
    try:
        return (0, int(str(handle), 16), str(handle))
    except ValueError:
        return (1, 0, str(handle))


def _r(value: float) -> float:
    rounded = round(float(value), _ROUND)
    return 0.0 if rounded == 0.0 else rounded


def pair_walls(
    lines: list[dict], *, thickness_min: float, thickness_max: float
) -> tuple[list[dict], list[dict]]:
    """``(candidates, omitted)`` for ``lines`` = ``[{handle, start, end}]``.

    A pair qualifies when the two lines are parallel within
    ``PARALLEL_TOL_DEG``, overlap along their direction by at least
    ``MIN_OVERLAP_SHARE`` of the shorter one, and lie ``[thickness_min,
    thickness_max]`` apart. Qualifying pairs are taken greedily, closest
    first (ties by handle), each line at most once; the candidates come back
    in the order of their first handle. Every other line is in ``omitted`` with
    the nearest overlapping parallel line it had, or the reason it had none.
    """
    items = []
    for row in lines:
        (x1, y1), (x2, y2) = row["start"], row["end"]
        u = _unit(x1, y1, x2, y2)
        items.append(
            {
                "handle": str(row["handle"]),
                "seg": ((float(x1), float(y1)), (float(x2), float(y2))),
                "u": u,
                "length": math.hypot(x2 - x1, y2 - y1),
            }
        )
    items.sort(key=lambda it: _handle_key(it["handle"]))

    qualifying: list[tuple[float, tuple, int, int]] = []
    nearest: dict[int, tuple[float, str]] = {}
    for i, a in enumerate(items):
        if a["u"] is None:
            continue
        for j in range(i + 1, len(items)):
            b = items[j]
            if b["u"] is None or _angle_between(a["u"], b["u"]) > PARALLEL_TOL_DEG:
                continue
            u = a["u"]
            a0, a1, ca = _frame(a["seg"], u)
            b0, b1, cb = _frame(b["seg"], u)
            overlap = min(a1, b1) - max(a0, b0)
            if overlap < MIN_OVERLAP_SHARE * min(a["length"], b["length"]) - 1e-9:
                continue
            spacing = abs(ca - cb)
            for k, other in ((i, b), (j, a)):
                best = nearest.get(k)
                if best is None or spacing < best[0]:
                    nearest[k] = (spacing, other["handle"])
            if thickness_min - 1e-9 <= spacing <= thickness_max + 1e-9:
                key = (_handle_key(a["handle"]), _handle_key(b["handle"]))
                qualifying.append((spacing, key, i, j))

    qualifying.sort(key=lambda q: (q[0], q[1]))
    used: set[int] = set()
    candidates: list[dict] = []
    for spacing, _key, i, j in qualifying:
        if i in used or j in used:
            continue
        used.update((i, j))
        a, b = items[i], items[j]
        u = a["u"]
        nx, ny = -u[1], u[0]
        a0, a1, ca = _frame(a["seg"], u)
        b0, b1, cb = _frame(b["seg"], u)
        s0, s1, c = (a0 + b0) / 2.0, (a1 + b1) / 2.0, (ca + cb) / 2.0
        axis = [
            [_r(s0 * u[0] + c * nx), _r(s0 * u[1] + c * ny)],
            [_r(s1 * u[0] + c * nx), _r(s1 * u[1] + c * ny)],
        ]
        candidates.append(
            {"handles": [a["handle"], b["handle"]], "axis": axis, "thickness": _r(spacing)}
        )
    candidates.sort(key=lambda c: _handle_key(c["handles"][0]))

    omitted: list[dict] = []
    for k, it in enumerate(items):
        if k in used:
            continue
        if it["u"] is None:
            reason = "a zero-length line has no direction to pair along"
        elif k in nearest:
            spacing, other = nearest[k]
            if thickness_min - 1e-9 <= spacing <= thickness_max + 1e-9:
                reason = (
                    f"its parallel partner {other} at {spacing:g} mm was paired closer with "
                    "another line"
                )
            else:
                reason = (
                    f"the nearest overlapping parallel line ({other}) is {spacing:g} mm away, "
                    f"outside the {thickness_min:g}-{thickness_max:g} mm thickness range"
                )
        else:
            reason = (
                f"no line parallel to it within {PARALLEL_TOL_DEG:g} degrees overlaps it by "
                f"half the shorter length"
            )
        omitted.append({"handle": it["handle"], "type": "LINE", "reason": reason})
    return candidates, omitted


# -- reading the drawing ---------------------------------------------------------


def _inside(region, *points) -> bool:
    if region is None:
        return True
    x0, y0, x1, y1 = region
    return all(x0 <= p[0] <= x1 and y0 <= p[1] <= y1 for p in points)


def _check_region(region):
    if region is None:
        return None
    if isinstance(region, (str, bytes)) or not isinstance(region, (list, tuple)):
        raise LiftArgsError(f"region: expected [x0, y0, x1, y1], got {region!r}")
    if len(region) != 4:
        raise LiftArgsError(f"region: expected [x0, y0, x1, y1], got {len(region)} values")
    try:
        x0, y0, x1, y1 = (float(v) for v in region)
    except (TypeError, ValueError):
        raise LiftArgsError(f"region: expected four numbers, got {region!r}") from None
    if not all(math.isfinite(v) for v in (x0, y0, x1, y1)):
        raise LiftArgsError(f"region: every value must be finite, got {region!r}")
    if x1 <= x0 or y1 <= y0:
        raise LiftArgsError(
            f"region: [x0, y0, x1, y1] needs x0 < x1 and y0 < y1, got {list(region)!r}"
        )
    return (x0, y0, x1, y1)


async def _entities(backend: AutoCADBackend, *, types, layer, region) -> list:
    from engineering.sheet.bom import all_entities  # lazy: sheet imports stay out of here

    found = []
    for entity in await all_entities(backend, layer=layer):
        if str(entity.type).upper() not in types:
            continue
        found.append(entity)
    if region is None:
        return found
    kept = []
    for entity in found:
        props = entity.properties or {}
        if str(entity.type).upper() in LINE_TYPES:
            points = [props.get("start"), props.get("end")]
        else:
            points = [props.get("insertion")]
        if all(points) and _inside(region, *(p[:2] for p in points)):
            kept.append(entity)
    return kept


# -- the two lifts --------------------------------------------------------------


async def _plan_walls(backend, *, layer, region, thickness_min, thickness_max) -> dict:
    from engineering.arch.layers import ARCH_ROLE_LAYER
    from engineering.arch.model import APP_ID

    wall_layer = ARCH_ROLE_LAYER["wall"]
    lines: list[dict] = []
    omitted: list[dict] = []
    for entity in await _entities(backend, types=LINE_TYPES, layer=layer, region=region):
        props = entity.properties or {}
        start, end = props.get("start"), props.get("end")
        if not start or not end:
            omitted.append(
                {
                    "handle": entity.handle,
                    "type": "LINE",
                    "reason": "the engine reported no start/end for it",
                }
            )
            continue
        if str(entity.layer or "").casefold() == wall_layer.casefold():
            raw = await backend.entity_get_xdata(entity.handle, APP_ID)
            if (raw.get("xdata") or {}).get(APP_ID):
                omitted.append(
                    {
                        "handle": entity.handle,
                        "type": "LINE",
                        "reason": "already carries an ACADMCP_ARCH record",
                    }
                )
                continue
        lines.append({"handle": entity.handle, "start": tuple(start[:2]), "end": tuple(end[:2])})
    candidates, unpaired = pair_walls(
        lines, thickness_min=thickness_min, thickness_max=thickness_max
    )
    omitted.extend(unpaired)
    omitted.sort(key=lambda row: _handle_key(row["handle"]))
    return {"candidates": candidates, "omitted": omitted, "layer": wall_layer}


async def _free_wall_ids(backend, count: int) -> list[str]:
    from engineering.arch.rooms import read_records

    taken = {wall.id for wall in (await read_records(backend))["walls"]}
    ids: list[str] = []
    number = 1
    while len(ids) < count:
        candidate = f"W{number}"
        if candidate not in taken:
            ids.append(candidate)
        number += 1
    return ids


async def _apply_walls(backend, plan: dict, material: str) -> tuple[list[dict], dict]:
    from engineering.arch.model import APP_ID, to_payload, to_values, wall_from_dict
    from engineering.mech.draw import _ensure_layers

    candidates = plan["candidates"]
    if not candidates:
        return [], {"layers_created": 0}
    wall_layer = plan["layer"]
    ids = await _free_wall_ids(backend, len(candidates))
    walls = [
        wall_from_dict(
            {
                "id": wall_id,
                "axis": candidate["axis"],
                "thickness": candidate["thickness"],
                "justification": "center",
                "material": material,
            },
            f"candidates[{index}]",
        )
        for index, (wall_id, candidate) in enumerate(zip(ids, candidates, strict=True))
    ]
    created = await _ensure_layers(backend, [wall_layer])  # before the first move
    lifted: list[dict] = []
    for wall, candidate in zip(walls, candidates, strict=True):
        values = to_values(to_payload(wall))
        for handle in candidate["handles"]:
            await backend.entity_set_properties(handle, layer=wall_layer)
            await backend.entity_set_xdata(handle, APP_ID, values)
        lifted.append(
            {
                "id": wall.id,
                "handles": list(candidate["handles"]),
                "axis": candidate["axis"],
                "thickness": candidate["thickness"],
                "material": wall.material,
                "layer": wall_layer,
            }
        )
    return lifted, {"layers_created": len(created)}


async def _plan_symbols(backend, *, layer, region) -> dict:
    from engineering.pid.graph import ATTRIBUTE_TAGS
    from engineering.pid.tags import parse_tag
    from engineering.pid.xdata import read_payload

    candidates: list[dict] = []
    omitted: list[dict] = []
    for entity in await _entities(backend, types=INSERT_TYPES, layer=layer, region=region):
        name = str((entity.properties or {}).get("block_name", ""))
        row = {"handle": entity.handle, "type": "INSERT", "block_name": name}
        if name.startswith("PID_"):
            omitted.append({**row, "reason": "a catalogue P&ID symbol; the reader knows it"})
            continue
        if await read_payload(backend, entity.handle) is not None:
            omitted.append({**row, "reason": "already carries an ACADMCP_PID record"})
            continue
        attributes = await backend.block_get_attributes(entity.handle)
        key = next((k for k in ATTRIBUTE_TAGS if str(attributes.get(k) or "").strip()), None)
        if key is None:
            omitted.append(
                {**row, "reason": f"no tag attribute ({', '.join(ATTRIBUTE_TAGS)}) with a value"}
            )
            continue
        tag = str(attributes[key]).strip()
        parsed = parse_tag(tag)
        if not parsed.get("valid"):
            reason = "; ".join(parsed.get("errors") or []) or f"{tag!r} does not parse"
            omitted.append({**row, "tag": tag, "reason": reason})
            continue
        candidates.append(
            {**row, "tag": tag, "attribute": key, "family": parsed.get("kind") or "equipment"}
        )
    return {"candidates": candidates, "omitted": omitted}


def lifted_symbol_payload(candidate: dict) -> dict:
    """The ``ACADMCP_PID`` symbol payload of a lifted INSERT.

    ``lifted: true`` is what makes ``engineering/pid/graph.py`` report the node
    as ``heuristic`` (0.6) instead of ``xdata`` (0.95); it carries no ports,
    because a foreign block has none we know - the reader infers them on the
    block's drawn box, as it does for any foreign block.
    """
    from engineering.pid.xdata import PAYLOAD_VERSION

    return {
        "v": PAYLOAD_VERSION,
        "kind": "symbol",
        "lifted": True,
        "family": candidate["family"],
        "symbol": None,
        "tag": candidate["tag"],
        "ports": {},
    }


async def _apply_symbols(backend, plan: dict) -> tuple[list[dict], dict]:
    from engineering.pid.xdata import write_payload

    lifted: list[dict] = []
    for candidate in plan["candidates"]:
        await write_payload(backend, candidate["handle"], lifted_symbol_payload(candidate))
        lifted.append(
            {"handle": candidate["handle"], "tag": candidate["tag"], "family": candidate["family"]}
        )
    return lifted, {}


# -- the entry point ------------------------------------------------------------


def _check_kind(kind) -> str:
    if not isinstance(kind, str) or kind.strip().lower() not in KINDS:
        later = ", ".join(LATER_KINDS)
        raise LiftArgsError(
            f"kind: {kind!r} is not a lift kind; kinds are {', '.join(KINDS)} "
            f"({later} is a later kind, not in this release)"
        )
    return kind.strip().lower()


def _check_material(material, *, required: bool) -> str | None:
    from engineering.arch.materials import WALL_HATCH_TABLE, WALL_MATERIALS, normalise_material

    if material is None:
        if required:
            raise LiftArgsError(
                "material: required to apply kind='walls' - the wall record names its "
                f"material and none is assumed; materials are {', '.join(WALL_MATERIALS)}"
            )
        return None
    if not isinstance(material, str) or normalise_material(material) not in WALL_HATCH_TABLE:
        raise LiftArgsError(
            f"material: unknown wall material {material!r}; "
            f"wall materials are {', '.join(WALL_MATERIALS)}"
        )
    return normalise_material(material)


async def lift_to_model(
    backend: AutoCADBackend,
    kind: str,
    *,
    material: str | None = None,
    layer: str | None = None,
    region=None,
    thickness_min: float = 50.0,
    thickness_max: float = 500.0,
    dry_run: bool = True,
) -> dict:
    """Find the candidates; with ``dry_run=False`` write their records in one transaction.

    Returns ``{ok, kind, dry_run, candidates, lifted, omitted, changes}``.
    Refused before anything is read (``LiftArgsError``): an unknown ``kind``,
    an unknown ``material``, no ``material`` on a walls apply, a malformed
    ``region``, and a thickness range that is not ``0 < min <= max``.
    """
    from backends.set_edits import changes_payload

    kind = _check_kind(kind)
    region = _check_region(region)
    if kind == "walls":
        material = _check_material(material, required=not dry_run)
        for name, value in (("thickness_min", thickness_min), ("thickness_max", thickness_max)):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise LiftArgsError(f"{name}: expected a number in mm, got {value!r}")
            if not math.isfinite(float(value)) or float(value) <= 0.0:
                raise LiftArgsError(f"{name}: must be a finite number above zero, got {value!r}")
        thickness_min, thickness_max = float(thickness_min), float(thickness_max)
        if thickness_min > thickness_max:
            raise LiftArgsError(
                f"thickness_min: {thickness_min:g} is above thickness_max {thickness_max:g}"
            )
        plan = await _plan_walls(
            backend,
            layer=layer,
            region=region,
            thickness_min=thickness_min,
            thickness_max=thickness_max,
        )
    else:
        plan = await _plan_symbols(backend, layer=layer, region=region)

    result = {
        "ok": True,
        "kind": kind,
        "dry_run": bool(dry_run),
        "candidates": plan["candidates"],
        "lifted": [],
        "omitted": plan["omitted"],
    }
    if kind == "walls":
        result["layer"] = plan["layer"]
        result["material"] = material
    if dry_run or not plan["candidates"]:
        result["changes"] = changes_payload(modified=0)
        return result

    import anyio

    begun = await backend.transaction_begin()
    if not isinstance(begun, dict) or not begun.get("ok"):
        detail = begun.get("error") if isinstance(begun, dict) else begun
        raise RuntimeError(
            f"lift_to_model: could not open a transaction ({detail}); nothing was written. "
            "If one is already open, close it with transaction_commit or transaction_rollback "
            "and retry."
        )
    try:
        if kind == "walls":
            lifted, counts = await _apply_walls(backend, plan, material)
            modified = sum(len(row["handles"]) for row in lifted)
        else:
            lifted, counts = await _apply_symbols(backend, plan)
            modified = len(lifted)
    except BaseException:
        with anyio.CancelScope(shield=True):
            await backend.transaction_rollback()
        raise
    await backend.transaction_commit()
    result["lifted"] = lifted
    result["changes"] = changes_payload(modified=modified, **counts)
    return result
