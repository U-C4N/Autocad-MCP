"""The search: parts placed one by one on grid sheets, orders and scoring rules tried.

One trial is greedy. Each part instance, in the trial's order, goes onto the
first sheet that takes it (a new sheet when none does), at the position its
scoring rule likes best among every position where its footprint meets no
other footprint. All feasible positions of one orientation come from a single
FFT correlation of the sheet's occupancy grid with the footprint, so no
position is skipped and holes between parts are found as well as edges.

Scoring rules (``MODES``), along the sheet's long axis ``u`` and across it ``v``:

``left``     bottom-left fill: smallest ``u``, then smallest ``v``.
``contact``  ``u + 0.1 v`` minus a bonus for the share of the part's
             surrounding cells already occupied by parts or the sheet edge -
             snug positions first (two weights, 0.5 and 2 sheet lengths).
``gravity``  smallest grown extent of the sheet's parts, ``2 u + v``.

A run is the deterministic trials (three orders x four rules) on a coarse
grid; ``effort`` adds random swaps around the best order and re-runs the best
few on a grid of two thirds the cell (``EFFORT``). The best result wins:
fewest parts left over, then fewest sheets, then the shortest used length on
the last sheet - which leaves the largest offcut.
"""

from __future__ import annotations

import math
import random
import time
from collections import OrderedDict
from dataclasses import dataclass, field

import numpy as np

from engineering.nesting.geometry import rotate
from engineering.nesting.raster import footprint, ring

__all__ = ["EFFORT", "MODES", "Packing", "Placement", "Shape", "pack"]

MODES = ("contact:0.5", "contact:2", "left", "gravity")

#: random trials, best candidates re-run on the fine grid, time budget (s)
EFFORT = {
    "quick": {"random": 0, "refine": 0, "seconds": 30.0},
    "normal": {"random": 20, "refine": 3, "seconds": 90.0},
    "thorough": {"random": 100, "refine": 6, "seconds": 300.0},
}

#: cells on the coarse search grid of one sheet (about 3.5 mm on a 3000 x 1500 sheet)
COARSE_CELLS = 360_000

#: the fine grid's cell is the coarse one divided by this
FINE_FACTOR = 1.5

#: memory for cached footprint spectra (complex64), bytes
SPECTRUM_BUDGET = 192 * 2**20


def _fast_size(n: int) -> int:
    """The smallest 5-smooth integer >= n (a size pocketfft transforms quickly)."""
    m = max(1, n)
    while True:
        x = m
        for p in (2, 3, 5):
            while x % p == 0:
                x //= p
        if x == 1:
            return m
        m += 1


@dataclass
class Orientation:
    angle: float
    polys: list
    w: float
    h: float
    mask: np.ndarray  # padded by one cell, float64
    ring: np.ndarray  # same shape as mask
    ring_cells: float
    sides: tuple[int, int, int, int]  # footprint cells on the left, right, bottom, top bbox edge


@dataclass
class Shape:
    """One part geometry, shared by every instance (copy) of congruent parts.

    ``polys`` are the outlines in canonical position (bounding-box minimum at
    the origin), the outer one first; only the filled outer outlines matter
    for spacing. ``angles`` are the orientations the parts may take.
    """

    key: int
    polys: list
    area: float
    angles: tuple
    _cache: dict = field(default_factory=dict, repr=False)

    def orientations(self, cell: float, r: float, k: int) -> list[Orientation]:
        cached = self._cache.get(cell)
        if cached is not None:
            return cached
        out = []
        for angle in self.angles:
            turned = [rotate(p, angle) for p in self.polys]
            low = np.vstack(turned).min(axis=0)
            turned = [p - low for p in turned]
            w, h = np.vstack(turned).max(axis=0)
            core = footprint(turned, cell, r, k)
            padded = np.zeros((core.shape[0] + 2, core.shape[1] + 2))
            padded[1:-1, 1:-1] = core
            around = ring(core).astype(float)
            right = min(k + max(int(math.ceil(w / cell)) - 1, 0), core.shape[1] - 1)
            top = min(k + max(int(math.ceil(h / cell)) - 1, 0), core.shape[0] - 1)
            sides = (
                int(core[:, k].sum()),
                int(core[:, right].sum()),
                int(core[k, :].sum()),
                int(core[top, :].sum()),
            )
            out.append(
                Orientation(
                    float(angle),
                    turned,
                    float(w),
                    float(h),
                    padded,
                    around,
                    float(around.sum()),
                    sides,
                )
            )
        self._cache[cell] = out
        return out


@dataclass(frozen=True)
class Placement:
    instance: int
    sheet: int
    angle: float
    x: float  # sheet coordinates of the oriented outline's bounding-box minimum
    y: float
    w: float
    h: float


@dataclass
class Packing:
    sheets: list  # list[list[Placement]]
    unplaced: list  # instance indices that fit on no sheet
    cell: float
    order: str
    mode: str
    used_length: float  # along the long axis, on the last sheet
    sequence: tuple = ()  # the instance order the trial used

    def key(self) -> tuple:
        return (len(self.unplaced), len(self.sheets), round(self.used_length, 6))


class _Spectra:
    """LRU cache of footprint spectra, complex64, bounded in bytes."""

    def __init__(self, budget: int = SPECTRUM_BUDGET):
        self.budget = budget
        self.used = 0
        self.items: OrderedDict = OrderedDict()

    def get(self, orientation: Orientation, size: tuple[int, int], with_ring: bool):
        key = (id(orientation), size, with_ring)
        hit = self.items.get(key)
        if hit is not None:
            self.items.move_to_end(key)
            return hit
        mask = np.conj(np.fft.rfft2(orientation.mask, s=size)).astype(np.complex64)
        around = (
            np.conj(np.fft.rfft2(orientation.ring, s=size)).astype(np.complex64)
            if with_ring
            else None
        )
        value = (mask, around)
        self.items[key] = value
        self.used += mask.nbytes + (around.nbytes if around is not None else 0)
        while self.used > self.budget and len(self.items) > 1:
            _, (m, a) = self.items.popitem(last=False)
            self.used -= m.nbytes + (a.nbytes if a is not None else 0)
        return value


class _Sheet:
    def __init__(self, shape: tuple[int, int], size: tuple[int, int], usable_area: float):
        self.grid = np.zeros(shape)
        self.size = size
        self.spectrum = np.fft.rfft2(self.grid, s=size)
        self.placements: list[Placement] = []
        self.free_area = usable_area
        self.failed: set[int] = set()
        self.extent = (0.0, 0.0)  # largest u, v reached by a part

    def occupy(self, i: int, j: int, orientation: Orientation) -> None:
        mh, mw = orientation.mask.shape
        self.grid[i : i + mh, j : j + mw] += orientation.mask
        self.spectrum = np.fft.rfft2(self.grid, s=self.size)


class _Board:
    """The fixed geometry of one sheet size at one cell size."""

    def __init__(self, width, height, margin, cell, r):
        self.width, self.height, self.margin = width, height, margin
        self.cell, self.r = cell, r
        self.k = max(1, int(math.ceil(r / cell)))
        self.uw, self.uh = width - 2 * margin, height - 2 * margin
        nx = self.k + int(math.ceil((self.uw + r) / cell)) + 2
        ny = self.k + int(math.ceil((self.uh + r) / cell)) + 2
        self.shape = (ny + 2, nx + 2)  # one padding cell all round, for the ring
        self.size = (_fast_size(ny + 2), _fast_size(nx + 2))
        self.long_x = width >= height
        self.length = width if self.long_x else height


def _trial(instances, order, board, mode, spectra, max_sheets, deadline=None):
    """One greedy pass; ``None`` when the deadline passed mid-way."""
    cell, margin = board.cell, board.margin
    weight = float(mode.split(":")[1]) if mode.startswith("contact") else 0.0
    sheets: list[_Sheet] = []
    unplaced: list[int] = []
    for index in order:
        if deadline is not None and time.perf_counter() > deadline:
            return None
        shape = instances[index]
        orientations = shape.orientations(cell, board.r, board.k)
        placed = False
        for sheet_no in range(len(sheets) + 1):
            if sheet_no == len(sheets):
                if max_sheets is not None and len(sheets) >= max_sheets:
                    break
                sheet = _Sheet(board.shape, board.size, board.uw * board.uh)
                fresh = True
            else:
                sheet = sheets[sheet_no]
                fresh = False
                if shape.key in sheet.failed or shape.area > sheet.free_area + 1e-9:
                    continue
            best = None
            for o in orientations:
                imax = int(math.floor((board.uh - o.h) / cell + 1e-9))
                jmax = int(math.floor((board.uw - o.w) / cell + 1e-9))
                if imax < 0 or jmax < 0:
                    continue
                mask_f, ring_f = spectra.get(o, board.size, weight > 0)
                hits = np.fft.irfft2(sheet.spectrum * mask_f, s=board.size)[: imax + 1, : jmax + 1]
                ii, jj = np.nonzero(hits < 0.5)
                if ii.size == 0:
                    continue
                x = margin + jj * cell
                y = margin + ii * cell
                if board.long_x:
                    u, v, eu, ev = x, y, o.w, o.h
                else:
                    u, v, eu, ev = y, x, o.h, o.w
                if mode == "left":
                    score = u * 1e4 + v
                elif mode == "gravity":
                    grown_u = np.maximum(sheet.extent[0], u + eu)
                    grown_v = np.maximum(sheet.extent[1], v + ev)
                    score = (2 * grown_u + grown_v) * 1e4 + u + 0.5 * v
                else:
                    touch = np.fft.irfft2(sheet.spectrum * ring_f, s=board.size)[ii, jj]
                    left, right, bottom, top = o.sides
                    touch = (
                        touch
                        + left * (jj == 0)
                        + right * (jj == jmax)
                        + bottom * (ii == 0)
                        + top * (ii == imax)
                    )
                    share = touch / max(o.ring_cells, 1.0)
                    score = u + 0.1 * v - weight * board.length * share
                t = int(np.argmin(score))
                candidate = (float(score[t]), o, int(ii[t]), int(jj[t]), float(x[t]), float(y[t]))
                if best is None or candidate[0] < best[0]:
                    best = candidate
            if best is None:
                if not fresh:
                    sheet.failed.add(shape.key)
                continue
            _, o, i, j, x, y = best
            if fresh:
                sheets.append(sheet)
            sheet.occupy(i, j, o)
            sheet.free_area -= shape.area
            if board.long_x:
                sheet.extent = (max(sheet.extent[0], x + o.w), max(sheet.extent[1], y + o.h))
            else:
                sheet.extent = (max(sheet.extent[0], y + o.h), max(sheet.extent[1], x + o.w))
            sheet.placements.append(Placement(index, sheet_no, o.angle, x, y, o.w, o.h))
            placed = True
            break
        if not placed:
            unplaced.append(index)
    used = sheets[-1].extent[0] if sheets else 0.0
    return [s.placements for s in sheets], unplaced, used


def _orders(instances) -> dict[str, list[int]]:
    def size(index):
        o = instances[index]
        stacked = np.vstack(o.polys)
        span = stacked.max(axis=0) - stacked.min(axis=0)
        return float(span[0]), float(span[1])

    indices = list(range(len(instances)))
    return {
        "area": sorted(indices, key=lambda i: -instances[i].area),
        "length": sorted(indices, key=lambda i: -max(size(i))),
        "box": sorted(indices, key=lambda i: -(size(i)[0] * size(i)[1])),
    }


def coarse_cell(width: float, height: float, margin: float) -> float:
    usable = max(width - 2 * margin, 1e-9) * max(height - 2 * margin, 1e-9)
    raw = math.sqrt(usable / COARSE_CELLS)
    return max(0.25, round(raw * 4) / 4)


def pack(
    instances: list[Shape],
    *,
    width: float,
    height: float,
    margin: float,
    r: float,
    effort: str = "normal",
    max_sheets: int | None = None,
    seed: int = 0,
    cell: float | None = None,
    clock=time.perf_counter,
) -> tuple[Packing, dict]:
    """Nest ``instances`` (one Shape per part copy) on ``width`` x ``height`` sheets.

    ``r`` is half the part spacing plus the flattening tolerance; ``margin``
    keeps every outline that far from the sheet edge. Returns the best
    packing and a search report (trials, seconds, cells, why it stopped).
    """
    plan = EFFORT[effort]
    started = clock()
    deadline = started + plan["seconds"]
    coarse = cell or coarse_cell(width, height, margin)
    fine = round(coarse / FINE_FACTOR, 4)
    spectra = _Spectra()
    rng = random.Random(seed)
    board = _Board(width, height, margin, coarse, r)
    results: list[Packing] = []
    trials = 0
    stopped = "trials"

    def run(order_name, order, mode, on_board) -> bool:
        """One trial; False when the time budget ran out (the first one always runs)."""
        nonlocal trials, stopped
        limit = deadline if results else None
        out = _trial(instances, order, on_board, mode, spectra, max_sheets, limit)
        if out is None:
            stopped = "time_limit"
            return False
        trials += 1
        placements, unplaced, used = out
        results.append(
            Packing(placements, unplaced, on_board.cell, order_name, mode, used, tuple(order))
        )
        return True

    deterministic = [
        (name, seq, mode) for name, seq in _orders(instances).items() for mode in MODES
    ]
    for order_name, order, mode in deterministic:
        if not run(order_name, order, mode, board):
            break
    # random swaps around the best order, within 70 % of the budget
    swaps_until = started + 0.7 * plan["seconds"]
    for _ in range(plan["random"] if stopped != "time_limit" else 0):
        if clock() > swaps_until:
            stopped = "time_limit"
            break
        best = min(results, key=Packing.key)
        order = list(best.sequence)
        for _swap in range(rng.randint(1, 3)):
            # swapping two copies of one shape changes nothing: pick different shapes
            for _attempt in range(8):
                a, b = rng.randrange(len(order)), rng.randrange(len(order))
                if instances[order[a]].key != instances[order[b]].key:
                    order[a], order[b] = order[b], order[a]
                    break
        mode = best.mode if rng.random() < 0.7 else rng.choice(MODES)
        if not run("swap", order, mode, board):
            break
    # the best distinct candidates again, on a grid of half the cell
    fine_board = _Board(width, height, margin, fine, r)
    seen: set = set()
    refined = 0
    for packing in sorted(results, key=Packing.key):
        if refined >= plan["refine"]:
            break
        signature = (packing.sequence, packing.mode)
        if signature in seen or packing.cell != coarse:
            continue
        seen.add(signature)
        if clock() > deadline or not run(packing.order, packing.sequence, packing.mode, fine_board):
            stopped = "time_limit"
            break
        refined += 1
    best = min(results, key=Packing.key)
    report = {
        "effort": effort,
        "trials": trials,
        "refined": refined,
        "seconds": round(clock() - started, 2),
        "cell_mm": coarse,
        "fine_cell_mm": fine,
        "winner": {"order": best.order, "rule": best.mode, "cell_mm": best.cell},
        "stopped_by": stopped,
    }
    return best, report
