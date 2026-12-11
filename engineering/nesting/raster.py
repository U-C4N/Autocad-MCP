"""Footprints: the grid cells a part, grown by half the spacing, may not share.

The packer works on a square grid of ``cell`` millimetres. A part's footprint
is every cell whose square lies within ``r`` (half the spacing, plus the
flattening tolerance) of the filled outline - decided exactly, square against
polygon, never by sampling the cell's centre. Two parts whose footprints share
no cell are therefore at least ``2 r`` apart: take the closest pair of points,
the cell holding their midpoint is within ``r`` of both, so both footprints
would hold it. That is the whole spacing guarantee, and the reason the
positions are whole cells: a part is only ever moved by grid steps, so its
footprint moves with it cell for cell.

Local grids are anchored at the shape's bounding-box minimum, ``k`` cells
before it on each axis (``k = ceil(r / cell)``), so a footprint is the same
array wherever the part lands.
"""

from __future__ import annotations

import math

import numpy as np

from engineering.nesting.geometry import points_in_polygon

__all__ = ["footprint", "ring"]


def _point_segment_distance(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    if length2 == 0.0:
        return np.hypot(px - ax, py - ay)
    t = np.clip(((px - ax) * dx + (py - ay) * dy) / length2, 0.0, 1.0)
    return np.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _segment_meets_box(ax, ay, bx, by, x0, y0, x1, y1):
    """Liang-Barsky clipping of one segment against many axis-aligned boxes."""
    tmin = np.zeros_like(x0)
    tmax = np.ones_like(x0)
    for p, q_lo, q_hi in ((bx - ax, ax - x0, x1 - ax), (by - ay, ay - y0, y1 - ay)):
        if p == 0.0:
            tmax = np.where((q_lo < 0) | (q_hi < 0), -1.0, tmax)
            continue
        t1, t2 = -q_lo / p, q_hi / p
        lo, hi = (t1, t2) if p > 0 else (t2, t1)
        tmin = np.maximum(tmin, lo)
        tmax = np.minimum(tmax, hi)
    return tmin <= tmax


def _box_distance(x0, y0, x1, y1, px, py):
    zero = np.zeros_like(x0)
    return np.hypot(
        np.maximum.reduce([x0 - px, zero, px - x1]), np.maximum.reduce([y0 - py, zero, py - y1])
    )


def _polygon_cells(poly, cell, r, k, shape):
    """The cells of a ``shape`` grid within ``r`` of the filled ``poly``."""
    mh, mw = shape
    lo = poly.min(axis=0)
    hi = poly.max(axis=0)
    b0 = max(0, int(math.floor((lo[0] - r) / cell)) + k - 1)
    b1 = min(mw, int(math.ceil((hi[0] + r) / cell)) + k + 1)
    a0 = max(0, int(math.floor((lo[1] - r) / cell)) + k - 1)
    a1 = min(mh, int(math.ceil((hi[1] + r) / cell)) + k + 1)
    out = np.zeros(shape, dtype=bool)
    if b0 >= b1 or a0 >= a1:
        return out
    x0, y0 = np.meshgrid((np.arange(b0, b1) - k) * cell, (np.arange(a0, a1) - k) * cell)
    x1, y1 = x0 + cell, y0 + cell
    cx, cy = x0 + cell / 2.0, y0 + cell / 2.0
    inside = points_in_polygon(cx, cy, poly)
    centre_gap = np.full(cx.shape, np.inf)
    n = len(poly)
    for a in range(n):
        b = (a + 1) % n
        centre_gap = np.minimum(
            centre_gap,
            _point_segment_distance(cx, cy, poly[a, 0], poly[a, 1], poly[b, 0], poly[b, 1]),
        )
    marked = inside | (centre_gap <= r)
    # A square whose centre is between r and r + half its diagonal away may
    # still come within r: decide those exactly (square against each edge).
    band = ~marked & (centre_gap <= r + cell * math.sqrt(0.5) + 1e-9)
    if band.any():
        bx0, by0, bx1, by1 = x0[band], y0[band], x1[band], y1[band]
        exact = np.full(bx0.shape, np.inf)
        for a in range(n):
            b = (a + 1) % n
            ax, ay, bx, by = poly[a, 0], poly[a, 1], poly[b, 0], poly[b, 1]
            gap = np.minimum(
                _box_distance(bx0, by0, bx1, by1, ax, ay), _box_distance(bx0, by0, bx1, by1, bx, by)
            )
            for qx, qy in ((bx0, by0), (bx1, by0), (bx0, by1), (bx1, by1)):
                gap = np.minimum(gap, _point_segment_distance(qx, qy, ax, ay, bx, by))
            hit = _segment_meets_box(ax, ay, bx, by, bx0, by0, bx1, by1)
            exact = np.minimum(exact, np.where(hit, 0.0, gap))
        marked[band] = exact <= r + 1e-9
    out[a0:a1, b0:b1] = marked
    return out


def footprint(polys, cell: float, r: float, k: int) -> np.ndarray:
    """Boolean footprint of outlines given in local coordinates (bbox minimum at 0, 0)."""
    stacked = np.vstack(polys)
    w, h = stacked.max(axis=0)
    shape = (
        k + int(math.ceil((h + r) / cell)) + 1,
        k + int(math.ceil((w + r) / cell)) + 1,
    )
    mask = np.zeros(shape, dtype=bool)
    for poly in polys:
        mask |= _polygon_cells(poly, cell, r, k, shape)
    return mask


def ring(mask: np.ndarray) -> np.ndarray:
    """The 4-neighbour cells around ``mask``, on a grid padded by one cell each side."""
    padded = np.zeros((mask.shape[0] + 2, mask.shape[1] + 2), dtype=bool)
    padded[1:-1, 1:-1] = mask
    grown = padded.copy()
    grown[1:, :] |= padded[:-1, :]
    grown[:-1, :] |= padded[1:, :]
    grown[:, 1:] |= padded[:, :-1]
    grown[:, :-1] |= padded[:, 1:]
    return grown & ~padded
