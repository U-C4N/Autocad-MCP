"""markup_ingest (AC9): red ink on a scanned or photographed sheet, back into the drawing.

A printed sheet comes back marked up in red. This module reads the scan, finds
the printed frame, fits the homography that carries the frame's four corners
onto the frame's drawing corners, and traces the red ink into polylines in
drawing coordinates. It never moves anything: the apply only adds polylines on
the markup layer (created red when missing), in one transaction.

The steps, each one plain numpy over a Pillow image:

* **The frame.** After a 3 x 3 median filter, a pixel is dark when all three
  channels are below 110 (red ink is never dark: its R channel is high). The
  frame's corners are the dark-pixel extremes of ``x + y`` and ``x - y`` (top
  left, bottom right, top right, bottom left), which holds for a frame rotated
  well under 45 degrees and for anything drawn inside it.
* **The homography.** Four point pairs, solved by numpy least squares on
  normalised coordinates (8 unknowns, ``h33 = 1``).
* **The alignment error.** Along each of the four edges, samples between 5 %
  and 95 % of the edge search the pixel normal (8 sheet mm either way) for the
  dark run nearest the corner-to-corner line; each run's centre is mapped by the
  homography and its distance to the frame rectangle's edge is measured in sheet
  millimetres. ``alignment_error_mm`` is the RMS of those distances: a frame
  printed true and scanned flat gives a few tenths, a sheet that bowed or
  creased gives more, and the corners alone could never show it.
* **The red ink.** R > 150, G < 110 and B < 110 after the same median filter;
  8-connected components (run-length union-find); each component's pixels are
  ordered along its principal axis, averaged in bins of half a sheet millimetre
  into a centre line, mapped, and simplified by Douglas-Peucker at 0.5 sheet mm.
  A component is traced along its spine, so a closed loop or a hook that doubles
  back on its own axis is reduced to that spine - the polyline is a markup
  trace, not a vectorisation.

``scale`` is drawing units per sheet millimetre (the plot scale's denominator,
1 for a sheet drawn at 1:1): the alignment error and the simplification
tolerance are sheet millimetres whatever the drawing's units.
"""

from __future__ import annotations

import math
from pathlib import Path

from backends.base import UnsupportedCapabilityError

CAPABILITY = "raster_markup"
INSTALL = 'pip install "autocad-mcp-pro[pdf]"'
DEFAULT_LAYER = "MARKUP"
MARKUP_COLOR = 1

#: A frame whose edges sit further than this from the fit is reported
#: ``alignment_ok: false`` - the traced ink is then only as good as that.
ALIGNMENT_LIMIT_MM = 1.0

DARK_MAX = 110
RED_MIN_R = 150
RED_MAX_GB = 110
EDGE_SEARCH_MM = 8.0
EDGE_SAMPLES = 60
BIN_MM = 0.5
SIMPLIFY_MM = 0.5
MIN_STROKE_MM = 1.0
#: The detected frame must cover at least this share of the image.
MIN_FRAME_SHARE = 0.05


class MarkupArgsError(ValueError):
    """An argument or an image this module refuses; the tool reports ``invalid_args``."""


def require_raster():
    """``(numpy, PIL.Image, PIL.ImageFilter)``, or the ``raster_markup`` refusal."""
    try:
        import numpy
        from PIL import Image, ImageFilter
    except ImportError as exc:
        # ``from None``: the envelope's message is the most specific one on the
        # chain, and "import of numpy halted" names no way forward.
        raise UnsupportedCapabilityError(
            CAPABILITY,
            f"markup_ingest needs numpy and Pillow to read a scan ({exc.name or 'one'} "
            f"is missing); install the pdf extra: {INSTALL}",
        ) from None
    return numpy, Image, ImageFilter


def raster_available() -> bool:
    """True when :func:`require_raster` would answer (both capability maps read this)."""
    try:
        require_raster()
    except UnsupportedCapabilityError:
        return False
    return True


def check_frame(frame) -> tuple[float, float, float, float]:
    if not isinstance(frame, (list, tuple)) or len(frame) != 4:
        raise MarkupArgsError(f"frame: expected [x0, y0, x1, y1], got {frame!r}")
    values = []
    for value in frame:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise MarkupArgsError(f"frame: expected four numbers, got {frame!r}")
        if not math.isfinite(float(value)):
            raise MarkupArgsError(f"frame: every value must be finite, got {frame!r}")
        values.append(float(value))
    x0, y0, x1, y1 = values
    if not (x1 > x0 and y1 > y0):
        raise MarkupArgsError(
            f"frame: expected x0 < x1 and y0 < y1 (the frame's lower-left and upper-right "
            f"drawing corners), got {frame!r}"
        )
    return x0, y0, x1, y1


def check_scale(scale) -> float:
    if isinstance(scale, bool) or not isinstance(scale, (int, float)):
        raise MarkupArgsError(f"scale: expected a number, got {scale!r}")
    if not math.isfinite(float(scale)) or float(scale) <= 0.0:
        raise MarkupArgsError(f"scale: must be a finite number above zero, got {scale!r}")
    return float(scale)


# ── geometry helpers ───────────────────────────────────────────────────────


def _normaliser(np, points):
    """A similarity that moves ``points`` to the origin at mean distance sqrt(2)."""
    centre = points.mean(axis=0)
    spread = np.sqrt(((points - centre) ** 2).sum(axis=1)).mean() or 1.0
    s = math.sqrt(2.0) / spread
    return np.array([[s, 0.0, -s * centre[0]], [0.0, s, -s * centre[1]], [0.0, 0.0, 1.0]])


def fit_homography(np, source, target):
    """The 3 x 3 homography carrying ``source`` points onto ``target`` (least squares)."""
    source = np.asarray(source, dtype=float)
    target = np.asarray(target, dtype=float)
    ts, tt = _normaliser(np, source), _normaliser(np, target)
    src = (ts @ np.c_[source, np.ones(len(source))].T).T[:, :2]
    dst = (tt @ np.c_[target, np.ones(len(target))].T).T[:, :2]
    rows, rhs = [], []
    for (u, v), (x, y) in zip(src, dst, strict=True):
        rows.append([u, v, 1.0, 0.0, 0.0, 0.0, -x * u, -x * v])
        rows.append([0.0, 0.0, 0.0, u, v, 1.0, -y * u, -y * v])
        rhs.extend([x, y])
    h, *_ = np.linalg.lstsq(np.array(rows), np.array(rhs), rcond=None)
    normalised = np.append(h, 1.0).reshape(3, 3)
    matrix = np.linalg.inv(tt) @ normalised @ ts
    return matrix / matrix[2, 2]


def apply_homography(np, matrix, points):
    points = np.asarray(points, dtype=float).reshape(-1, 2)
    mapped = (matrix @ np.c_[points, np.ones(len(points))].T).T
    return mapped[:, :2] / mapped[:, 2:3]


def douglas_peucker(points: list, tolerance: float) -> list:
    """Keep the vertices further than ``tolerance`` from the chord (iterative)."""
    if len(points) < 3:
        return list(points)
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        first, last = stack.pop()
        ax, ay = points[first]
        bx, by = points[last]
        dx, dy = bx - ax, by - ay
        chord = math.hypot(dx, dy)
        worst, index = -1.0, None
        for i in range(first + 1, last):
            px, py = points[i]
            if chord == 0.0:
                distance = math.hypot(px - ax, py - ay)
            else:
                distance = abs(dy * (px - ax) - dx * (py - ay)) / chord
            if distance > worst:
                worst, index = distance, i
        if index is not None and worst > tolerance:
            keep[index] = True
            stack.append((first, index))
            stack.append((index, last))
    return [p for p, kept in zip(points, keep, strict=True) if kept]


def _components(np, mask) -> list:
    """8-connected components of ``mask`` as ``(xs, ys)`` arrays (run-length union-find)."""
    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        return []
    breaks = np.flatnonzero((np.diff(ys) != 0) | (np.diff(xs) != 1)) + 1
    starts = np.r_[0, breaks]
    ends = np.r_[breaks, len(xs)]
    run_y = ys[starts]
    run_x0 = xs[starts]
    run_x1 = xs[ends - 1]
    parent = list(range(len(starts)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    # Runs are row-major; compare each row's runs with the previous row's.
    row_start: dict[int, int] = {}
    row_end: dict[int, int] = {}
    for i, y in enumerate(run_y.tolist()):
        row_start.setdefault(y, i)
        row_end[y] = i + 1
    x0s, x1s = run_x0.tolist(), run_x1.tolist()
    for y, first in row_start.items():
        if y - 1 not in row_start:
            continue
        prev, prev_end = row_start[y - 1], row_end[y - 1]
        j = prev
        for i in range(first, row_end[y]):
            while j < prev_end and x1s[j] < x0s[i] - 1:
                j += 1
            k = j
            while k < prev_end and x0s[k] <= x1s[i] + 1:
                a, b = find(i), find(k)
                if a != b:
                    parent[max(a, b)] = min(a, b)
                k += 1
    labels = np.array([find(i) for i in range(len(starts))])
    lengths = ends - starts
    pixel_label = np.repeat(labels, lengths)
    order = np.argsort(pixel_label, kind="stable")
    sorted_labels = pixel_label[order]
    cuts = np.flatnonzero(np.diff(sorted_labels)) + 1
    return [(xs[part], ys[part]) for part in np.split(order, cuts)]


# ── the reading ────────────────────────────────────────────────────────────


def _frame_corners(np, dark):
    ys, xs = np.nonzero(dark)
    if len(xs) < 50:
        raise MarkupArgsError(
            "no frame found: the image has no dark pixels to take a printed frame from; "
            "scan the whole sheet with its frame visible"
        )
    s, d = xs + ys, xs - ys
    picks = {
        "top_left": int(np.argmin(s)),
        "top_right": int(np.argmax(d)),
        "bottom_right": int(np.argmax(s)),
        "bottom_left": int(np.argmin(d)),
    }
    corners = {name: (float(xs[i]), float(ys[i])) for name, i in picks.items()}
    quad = [corners[n] for n in ("top_left", "top_right", "bottom_right", "bottom_left")]
    area = 0.0
    cross_signs = set()
    for i in range(4):
        (ax, ay), (bx, by), (cx, cy) = quad[i], quad[(i + 1) % 4], quad[(i + 2) % 4]
        area += ax * by - bx * ay
        cross = (bx - ax) * (cy - by) - (by - ay) * (cx - bx)
        cross_signs.add(cross > 0)
    area = abs(area) / 2.0
    height, width = dark.shape
    if len(cross_signs) != 1 or area < MIN_FRAME_SHARE * width * height:
        raise MarkupArgsError(
            "no frame found: the dark-pixel extremes do not enclose a frame "
            f"(they cover {100.0 * area / (width * height):.1f} % of the image); "
            "scan the whole sheet with its frame visible"
        )
    return corners


def _edge_points(np, dark, start, end, half_width_px):
    """Centres of the dark run nearest the line ``start``-``end``, sampled along it."""
    height, width = dark.shape
    p, q = np.asarray(start, float), np.asarray(end, float)
    length = float(np.hypot(*(q - p)))
    direction = (q - p) / length
    normal = np.array([-direction[1], direction[0]])
    offsets = np.arange(-half_width_px, half_width_px + 1, dtype=float)
    found = []
    for t in np.linspace(0.05, 0.95, EDGE_SAMPLES):
        base = p + t * (q - p)
        line = base[None, :] + offsets[:, None] * normal[None, :]
        cols = np.clip(np.rint(line[:, 0]).astype(int), 0, width - 1)
        rows = np.clip(np.rint(line[:, 1]).astype(int), 0, height - 1)
        hits = np.flatnonzero(dark[rows, cols])
        if len(hits) == 0:
            continue
        groups = np.split(hits, np.flatnonzero(np.diff(hits) != 1) + 1)
        centres = [offsets[g].mean() for g in groups]
        nearest = min(centres, key=abs)
        found.append(base + nearest * normal)
    return found


def analyse(image_path: str, frame, *, scale: float = 1.0) -> dict:
    """Read the scan: ``{image, corners_px, px_per_mm, alignment_error_mm, polylines, omitted}``.

    Refused (``MarkupArgsError``): a malformed ``frame`` or ``scale``, a file no
    image reader opens, an image with no frame. ``UnsupportedCapabilityError``
    (``raster_markup``) without numpy or Pillow.
    """
    np, Image, ImageFilter = require_raster()
    x0, y0, x1, y1 = check_frame(frame)
    scale = check_scale(scale)
    path = Path(image_path)
    if not path.is_file():
        raise FileNotFoundError(f"markup_ingest: {image_path} does not exist")
    try:
        with Image.open(path) as opened:
            image = opened.convert("RGB")
    except Exception as exc:  # Pillow raises several unrelated types here
        raise MarkupArgsError(
            f"image_path: {image_path} is not an image this server can read ({exc})"
        ) from exc
    filtered = np.asarray(image.filter(ImageFilter.MedianFilter(3)))
    red_ch, green, blue = filtered[..., 0], filtered[..., 1], filtered[..., 2]
    dark = filtered.max(axis=2) < DARK_MAX
    red = (red_ch > RED_MIN_R) & (green < RED_MAX_GB) & (blue < RED_MAX_GB)

    corners = _frame_corners(np, dark)
    order = ("top_left", "top_right", "bottom_right", "bottom_left")
    drawing_corners = {
        "top_left": (x0, y1),
        "top_right": (x1, y1),
        "bottom_right": (x1, y0),
        "bottom_left": (x0, y0),
    }
    matrix = fit_homography(np, [corners[n] for n in order], [drawing_corners[n] for n in order])

    # Pixels per sheet millimetre, from the four detected edge lengths.
    sheet_w, sheet_h = (x1 - x0) / scale, (y1 - y0) / scale
    edge_px = [
        math.dist(corners["top_left"], corners["top_right"]) / sheet_w,
        math.dist(corners["bottom_left"], corners["bottom_right"]) / sheet_w,
        math.dist(corners["top_left"], corners["bottom_left"]) / sheet_h,
        math.dist(corners["top_right"], corners["bottom_right"]) / sheet_h,
    ]
    px_per_mm = sum(edge_px) / 4.0

    # The alignment error: frame-edge pixels against the fitted rectangle.
    half_width = max(2, int(round(EDGE_SEARCH_MM * px_per_mm)))
    edges = (
        ("top_left", "top_right", 1, y1),
        ("top_right", "bottom_right", 0, x1),
        ("bottom_right", "bottom_left", 1, y0),
        ("bottom_left", "top_left", 0, x0),
    )
    distances: list[float] = []
    for start, end, axis, value in edges:
        found = _edge_points(np, dark, corners[start], corners[end], half_width)
        if not found:
            continue
        mapped = apply_homography(np, matrix, found)
        distances.extend((abs(mapped[:, axis] - value) / scale).tolist())
    if len(distances) < EDGE_SAMPLES:
        raise MarkupArgsError(
            f"no frame found: only {len(distances)} of {4 * EDGE_SAMPLES} edge samples met "
            "a dark line between the detected corners; scan the whole sheet with its frame "
            "visible"
        )
    alignment = math.sqrt(sum(d * d for d in distances) / len(distances))

    # The red ink.
    polylines: list[dict] = []
    omitted: list[dict] = []
    bin_px = max(1.0, BIN_MM * px_per_mm)
    min_px = MIN_STROKE_MM * px_per_mm
    tolerance = SIMPLIFY_MM * scale
    margin = 2.0 * scale
    for xs, ys in _components(np, red):
        pixels = np.c_[xs, ys].astype(float)
        centre = pixels.mean(axis=0)
        if len(pixels) >= 2:
            _, _, vt = np.linalg.svd(pixels - centre, full_matrices=False)
            axis_dir = vt[0]
        else:
            axis_dir = np.array([1.0, 0.0])
        t = (pixels - centre) @ axis_dir
        extent = float(t.max() - t.min())
        if extent < min_px:
            spot = apply_homography(np, matrix, [centre])[0]
            omitted.append(
                {
                    "at": [round(float(spot[0]), 3), round(float(spot[1]), 3)],
                    "pixels": int(len(pixels)),
                    "reason": f"shorter than {MIN_STROKE_MM:g} sheet mm",
                }
            )
            continue
        bins = np.floor((t - t.min()) / bin_px).astype(int)
        counts = np.bincount(bins)
        sum_x = np.bincount(bins, weights=pixels[:, 0])
        sum_y = np.bincount(bins, weights=pixels[:, 1])
        present = counts > 0
        spine = np.c_[sum_x[present] / counts[present], sum_y[present] / counts[present]]
        mapped = apply_homography(np, matrix, spine)
        points = [(float(x), float(y)) for x, y in mapped]
        points = douglas_peucker(points, tolerance)
        if (points[0][0], points[0][1]) > (points[-1][0], points[-1][1]):
            points.reverse()
        rounded = [[round(x, 3), round(y, 3)] for x, y in points]
        inside = all(
            x0 - margin <= x <= x1 + margin and y0 - margin <= y <= y1 + margin for x, y in points
        )
        if not inside:
            omitted.append(
                {"points": rounded, "pixels": int(len(pixels)), "reason": "outside the frame"}
            )
            continue
        length = sum(math.dist(a, b) for a, b in zip(points, points[1:], strict=False)) / scale
        polylines.append(
            {"points": rounded, "pixels": int(len(pixels)), "length_mm": round(length, 2)}
        )
    polylines.sort(key=lambda row: (row["points"][0][0], row["points"][0][1]))

    return {
        "image": {"path": str(path), "px": [image.width, image.height]},
        "corners_px": {name: [round(x, 1), round(y, 1)] for name, (x, y) in corners.items()},
        "px_per_mm": round(px_per_mm, 3),
        "homography": [[float(v) for v in row] for row in matrix],
        "alignment_error_mm": round(alignment, 3),
        "alignment_ok": alignment <= ALIGNMENT_LIMIT_MM,
        "edge_samples": len(distances),
        "polylines": polylines,
        "omitted": omitted,
    }


async def markup_ingest(
    backend,
    image_path: str,
    frame,
    *,
    layer: str = DEFAULT_LAYER,
    dry_run: bool = True,
    scale: float = 1.0,
) -> dict:
    """Trace the scan; with ``dry_run=False`` add the polylines on ``layer`` in one transaction.

    Returns ``{ok, dry_run, layer, layer_created, frame, scale, alignment_error_mm,
    alignment_ok, polylines, created, omitted, changes, ...the reading}``. Nothing
    but ``layer`` changes: the layer is created (colour 1) only when the apply
    has a polyline to put on it.
    """
    import anyio

    require_raster()
    if not isinstance(layer, str) or not layer.strip():
        raise MarkupArgsError(f"layer: expected a layer name, got {layer!r}")
    layer = layer.strip()
    check_frame(frame)
    scale = check_scale(scale)
    reading = await anyio.to_thread.run_sync(lambda: analyse(image_path, frame, scale=scale))
    result = {
        "ok": True,
        "dry_run": bool(dry_run),
        "layer": layer,
        "layer_created": False,
        "frame": [float(v) for v in frame],
        "scale": scale,
        **reading,
        "created": [],
    }
    if dry_run or not reading["polylines"]:
        result["changes"] = _changes([], layer_created=False)
        return result

    begun = await backend.transaction_begin()
    if not isinstance(begun, dict) or not begun.get("ok"):
        detail = begun.get("error") if isinstance(begun, dict) else begun
        raise RuntimeError(
            f"markup_ingest: could not open a transaction ({detail}); nothing was written. "
            "If one is already open, close it with transaction_commit or transaction_rollback "
            "and retry."
        )
    created: list[dict] = []
    try:
        existing = {row.name.lower() for row in await backend.layer_list()}
        if layer.lower() not in existing:
            await backend.layer_create(name=layer, color=MARKUP_COLOR)
            result["layer_created"] = True
        for row in reading["polylines"]:
            info = await backend.entity_create_polyline(points=row["points"], layer=layer)
            created.append({"handle": info.handle, "points": row["points"]})
    except BaseException:
        with anyio.CancelScope(shield=True):
            await backend.transaction_rollback()
        raise
    await backend.transaction_commit()
    result["created"] = created
    result["changes"] = _changes(
        [row["handle"] for row in created], layer_created=result["layer_created"]
    )
    return result


def _changes(added: list[str], *, layer_created: bool) -> dict:
    return {
        "added": list(added),
        "deleted": [],
        "counts": {
            "added": len(added),
            "deleted": 0,
            "modified": 0,
            "layers_created": int(layer_created),
        },
        "complete": True,
    }
