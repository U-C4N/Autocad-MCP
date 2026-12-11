"""Plane geometry for nesting: polygons as ``(n, 2)`` float arrays, no I/O.

A polygon here is an outline flattened from CAD geometry: its vertices in
order, the closing edge implied (the first vertex is not repeated). Every
function is pure and vectorised with numpy; nothing reads or writes a drawing.
"""

from __future__ import annotations

import math

import numpy as np

__all__ = [
    "bbox",
    "congruent_angle",
    "convex_hull",
    "points_in_polygon",
    "polygon_area",
    "polygon_distance",
    "polygon_perimeter",
    "rotate",
]


def polygon_area(poly: np.ndarray) -> float:
    """Unsigned shoelace area."""
    x, y = poly[:, 0], poly[:, 1]
    return 0.5 * abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))))


def polygon_perimeter(poly: np.ndarray) -> float:
    return float(np.hypot(*(np.roll(poly, -1, axis=0) - poly).T).sum())


def bbox(poly: np.ndarray) -> tuple[float, float, float, float]:
    lo = poly.min(axis=0)
    hi = poly.max(axis=0)
    return float(lo[0]), float(lo[1]), float(hi[0]), float(hi[1])


def rotate(poly: np.ndarray, degrees: float) -> np.ndarray:
    """``poly`` turned counter-clockwise about the origin; exact for multiples of 90."""
    quarter = degrees / 90.0
    if quarter == int(quarter):
        c, s = ((1, 0), (0, 1), (-1, 0), (0, -1))[int(quarter) % 4]
    else:
        t = math.radians(degrees)
        c, s = math.cos(t), math.sin(t)
    return poly @ np.array([[c, -s], [s, c]], dtype=float).T


def points_in_polygon(px: np.ndarray, py: np.ndarray, poly: np.ndarray) -> np.ndarray:
    """Even-odd test of every point ``(px, py)`` against ``poly`` (boundary: either side)."""
    inside = np.zeros(np.shape(px), dtype=bool)
    x0, y0 = poly[:, 0], poly[:, 1]
    x1, y1 = np.roll(x0, -1), np.roll(y0, -1)
    for a in range(len(poly)):
        ya, yb = y0[a], y1[a]
        if ya == yb:
            continue
        crosses = (ya > py) != (yb > py)
        x_at = x0[a] + (py - ya) * (x1[a] - x0[a]) / (yb - ya)
        inside ^= crosses & (px < x_at)
    return inside


def _point_edge_distances(points: np.ndarray, poly: np.ndarray) -> np.ndarray:
    """Distance of each point to the nearest edge of ``poly``."""
    a = poly
    b = np.roll(poly, -1, axis=0)
    d = b - a
    length2 = np.where((d * d).sum(axis=1) == 0.0, 1.0, (d * d).sum(axis=1))
    rel = points[:, None, :] - a[None, :, :]
    t = np.clip((rel * d[None, :, :]).sum(axis=2) / length2[None, :], 0.0, 1.0)
    nearest = a[None, :, :] + t[:, :, None] * d[None, :, :]
    return np.hypot(*(points[:, None, :] - nearest).transpose(2, 0, 1)).min(axis=1)


def _edges_cross(pa: np.ndarray, pb: np.ndarray) -> bool:
    """Does any edge of ``pa`` properly or improperly intersect any edge of ``pb``?"""
    a0, a1 = pa, np.roll(pa, -1, axis=0)
    b0, b1 = pb, np.roll(pb, -1, axis=0)

    def orient(p, q, r):
        return (q[..., 0] - p[..., 0]) * (r[..., 1] - p[..., 1]) - (q[..., 1] - p[..., 1]) * (
            r[..., 0] - p[..., 0]
        )

    A0, A1 = a0[:, None, :], a1[:, None, :]
    B0, B1 = b0[None, :, :], b1[None, :, :]
    d1 = orient(B0, B1, A0)
    d2 = orient(B0, B1, A1)
    d3 = orient(A0, A1, B0)
    d4 = orient(A0, A1, B1)
    return bool((((d1 > 0) != (d2 > 0)) & ((d3 > 0) != (d4 > 0))).any())


def polygon_distance(pa: np.ndarray, pb: np.ndarray) -> float:
    """Smallest distance between two filled polygons; 0.0 when they touch or overlap."""
    if (
        points_in_polygon(pa[:1, 0], pa[:1, 1], pb).any()
        or points_in_polygon(pb[:1, 0], pb[:1, 1], pa).any()
    ):
        return 0.0
    if _edges_cross(pa, pb):
        return 0.0
    return float(min(_point_edge_distances(pa, pb).min(), _point_edge_distances(pb, pa).min()))


def convex_hull(points: np.ndarray) -> np.ndarray:
    """Andrew's monotone chain; counter-clockwise, no repeated vertex."""
    pts = np.unique(np.round(points, 9), axis=0)
    if len(pts) < 3:
        return pts
    order = np.lexsort((pts[:, 1], pts[:, 0]))
    pts = pts[order]

    def half(seq):
        out: list = []
        for p in seq:
            while len(out) >= 2:
                (x1, y1), (x2, y2) = out[-2], out[-1]
                if (x2 - x1) * (p[1] - y1) - (y2 - y1) * (p[0] - x1) > 0:
                    break
                out.pop()
            out.append(p)
        return out

    lower = half(pts)
    upper = half(pts[::-1])
    return np.array(lower[:-1] + upper[:-1], dtype=float)


def congruent_angle(reference: np.ndarray, other: np.ndarray, angles, tol: float) -> float | None:
    """The angle of ``angles`` that turns ``reference`` into ``other`` up to a translation.

    Both are outlines as flattened from CAD; ``None`` when no candidate angle
    matches every vertex within ``tol``. Mirror images never match.
    """
    if len(reference) != len(other):
        return None
    if abs(polygon_area(reference) - polygon_area(other)) > tol * max(
        1.0, polygon_perimeter(reference)
    ):
        return None
    target = other - other.min(axis=0)
    for angle in angles:
        turned = rotate(reference, angle)
        turned = turned - turned.min(axis=0)
        if np.abs(turned.max(axis=0) - target.max(axis=0)).max() > tol:
            continue
        gaps = np.hypot(
            turned[:, None, 0] - target[None, :, 0], turned[:, None, 1] - target[None, :, 1]
        ).min(axis=1)
        if gaps.max() <= tol:
            return float(angle)
    return None
