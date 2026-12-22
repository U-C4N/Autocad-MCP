"""Single-stroke lettering in the proportions of ISO 3098, type B, vertical.

The README's wordmark and the text on the explainer's sheet are drawn with it:
a glyph is a few strokes, not an outline, so it can be drawn on like any other
line, it needs no font file on the reader's machine, and the shapes are this
repository's own (authored here, no font was traced). ``write_font`` turns the
same strokes into the small web font the explainer page sets its words in.

Units: ten to the cap height, seven to the x-height, one to the stroke. A glyph
is ``(width, strokes)``; a stroke is a list of ``("M" | "L", x, y)`` points and
``("E", cx, cy, rx, ry, a0, a1)`` elliptical arcs, angles in degrees, swept
from ``a0`` to ``a1`` whichever way that goes. Y points up.
"""

from __future__ import annotations

import math

CAP = 10.0
#: Centre line to centre line between two neighbouring glyphs (two stroke
#: widths of clear space plus one stroke), and the width of a word space.
GAP = 3.0
SPACE = 4.0

_BOWL = [("E", 2.5, 4.5, 2.5, 2.5, 0, 180), ("L", 0, 2.5), ("E", 2.5, 2.5, 2.5, 2.5, 180, 360)]
_BOWL = [*_BOWL, ("L", 5, 4.5)]
_OVAL = [("E", 3, 7, 3, 3, 0, 180), ("L", 0, 3), ("E", 3, 3, 3, 3, 180, 360), ("L", 6, 7)]


def _line(*points: float) -> list[tuple]:
    pairs = list(zip(points[::2], points[1::2], strict=True))
    return [("M" if i == 0 else "L", x, y) for i, (x, y) in enumerate(pairs)]


GLYPHS: dict[str, tuple[float, list[list[tuple]]]] = {
    "A": (7, [_line(0, 0, 3.5, 10, 7, 0), _line(1.12, 3.2, 5.88, 3.2)]),
    "B": (
        6,
        [
            [*_line(0, 0, 0, 10, 3.3, 10), ("E", 3.3, 7.65, 2.35, 2.35, 90, -90), ("L", 0, 5.3)],
            [*_line(3.3, 5.3), ("E", 3.35, 2.65, 2.65, 2.65, 90, -90), ("L", 0, 0)],
        ],
    ),
    "C": (6, [[("E", 3, 7, 3, 3, 18, 180), ("L", 0, 3), ("E", 3, 3, 3, 3, 180, 342)]]),
    "D": (
        6,
        [
            [
                *_line(0, 0, 0, 10, 2.6, 10),
                ("E", 2.6, 6.6, 3.4, 3.4, 90, 0),
                ("L", 6, 3.4),
                ("E", 2.6, 3.4, 3.4, 3.4, 0, -90),
                ("L", 0, 0),
            ]
        ],
    ),
    "E": (5, [_line(5, 10, 0, 10, 0, 0, 5, 0), _line(0, 5.2, 4.2, 5.2)]),
    "F": (5, [_line(5, 10, 0, 10, 0, 0), _line(0, 5.2, 4.2, 5.2)]),
    "G": (
        6,
        [
            [
                ("E", 3, 7, 3, 3, 22, 180),
                ("L", 0, 3),
                ("E", 3, 3, 3, 3, 180, 360),
                ("L", 6, 4.8),
                ("L", 3.4, 4.8),
            ]
        ],
    ),
    "H": (6, [_line(0, 0, 0, 10), _line(6, 0, 6, 10), _line(0, 5.2, 6, 5.2)]),
    "I": (0, [_line(0, 0, 0, 10)]),
    "J": (4, [[*_line(4, 10, 4, 2), ("E", 2, 2, 2, 2, 0, -155)]]),
    "K": (6, [_line(0, 0, 0, 10), _line(5.8, 10, 0, 3.6), _line(2.1, 5.9, 6, 0)]),
    "L": (5, [_line(0, 10, 0, 0, 5, 0)]),
    "M": (8, [_line(0, 0, 0, 10, 4, 3.4, 8, 10, 8, 0)]),
    "N": (6, [_line(0, 0, 0, 10, 6, 0, 6, 10)]),
    "O": (6, [_OVAL]),
    "P": (6, [[*_line(0, 0, 0, 10, 3.2, 10), ("E", 3.2, 7.2, 2.8, 2.8, 90, -90), ("L", 0, 4.4)]]),
    "Q": (6, [_OVAL, _line(3.6, 2.6, 6.4, -0.6)]),
    "R": (
        6,
        [
            [*_line(0, 0, 0, 10, 3.2, 10), ("E", 3.2, 7.2, 2.8, 2.8, 90, -90), ("L", 0, 4.4)],
            _line(3.1, 4.4, 6, 0),
        ],
    ),
    "S": (
        6,
        [[("E", 3, 7.55, 2.85, 2.45, 25, 270), ("E", 3, 2.55, 3, 2.55, 90, -155)]],
    ),
    "T": (6, [_line(0, 10, 6, 10), _line(3, 10, 3, 0)]),
    "U": (6, [[*_line(0, 10, 0, 3), ("E", 3, 3, 3, 3, 180, 360), ("L", 6, 10)]]),
    "V": (7, [_line(0, 10, 3.5, 0, 7, 10)]),
    "W": (10, [_line(0, 10, 2.5, 0, 5, 8.4, 7.5, 0, 10, 10)]),
    "X": (6.4, [_line(0, 0, 6.4, 10), _line(0, 10, 6.4, 0)]),
    "Y": (6.6, [_line(0, 10, 3.3, 4.8, 6.6, 10), _line(3.3, 4.8, 3.3, 0)]),
    "Z": (6, [_line(0, 10, 6, 10, 0, 0, 6, 0)]),
    "0": (
        5.6,
        [
            [
                ("E", 2.8, 7.2, 2.8, 2.8, 0, 180),
                ("L", 0, 2.8),
                ("E", 2.8, 2.8, 2.8, 2.8, 180, 360),
                ("L", 5.6, 7.2),
            ]
        ],
    ),
    "1": (2.6, [_line(0, 7.6, 2.6, 10, 2.6, 0)]),
    "2": (5.6, [[("E", 2.8, 7.2, 2.8, 2.8, 168, -42), ("L", 0, 0), ("L", 5.6, 0)]]),
    "3": (
        5.6,
        [[("E", 2.8, 7.6, 2.45, 2.4, 158, -90), ("E", 2.8, 2.6, 2.8, 2.6, 90, -158)]],
    ),
    "4": (6, [_line(3.2, 10, 0, 2.8, 6, 2.8), _line(4.4, 5.2, 4.4, 0)]),
    "5": (5.6, [[*_line(5, 10, 0.7, 10, 0.3, 5.2), ("E", 2.7, 3.25, 2.9, 3.25, 143, -155)]]),
    "6": (
        5.6,
        [[("E", 5.6, 2.8, 5.6, 7.2, 100, 180), ("E", 2.8, 2.8, 2.8, 2.8, 180, 540)]],
    ),
    "7": (5.6, [_line(0, 10, 5.6, 10, 2, 0)]),
    "8": (
        5.6,
        [[("E", 2.8, 7.65, 2.35, 2.35, 270, -90)], [("E", 2.8, 2.65, 2.8, 2.65, 90, 450)]],
    ),
    "9": (
        5.6,
        [[("E", 0, 7.2, 5.6, 7.2, -80, 0), ("E", 2.8, 7.2, 2.8, 2.8, 0, 360)]],
    ),
    "a": (5, [_BOWL, _line(5, 7, 5, 0)]),
    "b": (5, [_line(0, 10, 0, 0), _BOWL]),
    "c": (
        4.8,
        [[("E", 2.5, 4.5, 2.5, 2.5, 25, 180), ("L", 0, 2.5), ("E", 2.5, 2.5, 2.5, 2.5, 180, 335)]],
    ),
    "d": (5, [_BOWL, _line(5, 10, 5, 0)]),
    "e": (
        5,
        [
            [
                *_line(0, 3.6, 5, 3.6, 5, 4.5),
                ("E", 2.5, 4.5, 2.5, 2.5, 0, 180),
                ("L", 0, 2.5),
                ("E", 2.5, 2.5, 2.5, 2.5, 180, 325),
            ]
        ],
    ),
    "f": (
        3.4,
        [[*_line(1, 0, 1, 8), ("E", 3, 8, 2, 2, 180, 90), ("L", 3.4, 10)], _line(0, 7, 3.1, 7)],
    ),
    "g": (5, [_BOWL, [*_line(5, 7, 5, -0.5), ("E", 2.5, -0.5, 2.5, 2.5, 0, -150)]]),
    "h": (5, [_line(0, 10, 0, 0), [("E", 2.5, 4.5, 2.5, 2.5, 180, 0), ("L", 5, 0)]]),
    "i": (0, [_line(0, 7, 0, 0), _line(0, 9.6, 0, 9.9)]),
    "j": (
        1.6,
        [[*_line(1.6, 7, 1.6, -1.4), ("E", 0, -1.4, 1.6, 1.6, 0, -90)], _line(1.6, 9.6, 1.6, 9.9)],
    ),
    "k": (4.6, [_line(0, 10, 0, 0), _line(4.4, 7, 0, 2.6), _line(1.7, 4.3, 4.6, 0)]),
    "l": (1.6, [[*_line(0, 10, 0, 1.6), ("E", 1.6, 1.6, 1.6, 1.6, 180, 270)]]),
    "m": (
        8,
        [
            _line(0, 7, 0, 0),
            [("E", 2, 5, 2, 2, 180, 0), ("L", 4, 0)],
            [("E", 6, 5, 2, 2, 180, 0), ("L", 8, 0)],
        ],
    ),
    "n": (5, [_line(0, 7, 0, 0), [("E", 2.5, 4.5, 2.5, 2.5, 180, 0), ("L", 5, 0)]]),
    "o": (5, [_BOWL]),
    "p": (5, [_line(0, 7, 0, -3), _BOWL]),
    "q": (5, [_BOWL, _line(5, 7, 5, -3)]),
    "r": (3.2, [_line(0, 7, 0, 0), [("E", 2.8, 4.2, 2.8, 2.8, 180, 82)]]),
    "s": (
        4.4,
        [[("E", 2.2, 5.3, 2.05, 1.7, 25, 270), ("E", 2.2, 1.8, 2.2, 1.8, 90, -155)]],
    ),
    "t": (
        3.4,
        [[*_line(1, 9.6, 1, 2), ("E", 3, 2, 2, 2, 180, 270), ("L", 3.4, 0)], _line(0, 7, 3.2, 7)],
    ),
    "u": (5, [[*_line(0, 7, 0, 2.5), ("E", 2.5, 2.5, 2.5, 2.5, 180, 360)], _line(5, 7, 5, 0)]),
    "v": (5, [_line(0, 7, 2.5, 0, 5, 7)]),
    "w": (7.6, [_line(0, 7, 1.9, 0, 3.8, 5.8, 5.7, 0, 7.6, 7)]),
    "x": (4.8, [_line(0, 0, 4.8, 7), _line(0, 7, 4.8, 0)]),
    "y": (5, [_line(0, 7, 2.5, 0), _line(5, 7, 1.4, -3)]),
    "z": (4.6, [_line(0, 7, 4.6, 7, 0, 0, 4.6, 0)]),
    "Ø": (6, [_OVAL, _line(-0.6, -1.2, 6.6, 11.2)]),
    "-": (4, [_line(0, 4.6, 4, 4.6)]),
    "_": (5.4, [_line(0, -1.4, 5.4, -1.4)]),
    ".": (0, [_line(0, 0, 0, 0.3)]),
    ",": (0.6, [_line(0.6, 0.3, 0, -1.6)]),
    ":": (0, [_line(0, 0.8, 0, 1.1), _line(0, 5.6, 0, 5.9)]),
    "/": (4.4, [_line(0, -1, 4.4, 11)]),
    "+": (5, [_line(2.5, 2.1, 2.5, 7.1), _line(0, 4.6, 5, 4.6)]),
    "=": (5, [_line(0, 6, 5, 6), _line(0, 3.4, 5, 3.4)]),
    "*": (4.2, [_line(2.1, 9.8, 2.1, 5), _line(0, 8.6, 4.2, 6.2), _line(0, 6.2, 4.2, 8.6)]),
    "×": (4.4, [_line(0, 1.4, 4.4, 5.8), _line(0, 5.8, 4.4, 1.4)]),
    "°": (2.4, [[("E", 1.2, 8.8, 1.2, 1.2, 0, 360)]]),
    "(": (2, [[("E", 5, 4.5, 5, 7, 128, 232)]]),
    ")": (2, [[("E", -3, 4.5, 5, 7, 52, -52)]]),
    "'": (0, [_line(0, 10, 0, 7.6)]),
    "?": (
        5,
        [
            [("E", 2.5, 7.5, 2.5, 2.5, 165, -50), ("L", 2.5, 3.6), ("L", 2.5, 2.8)],
            _line(2.5, 0, 2.5, 0.3),
        ],
    ),
    "✓": (6.4, [_line(0, 4.2, 2.4, 1, 6.4, 8.4)]),
}


def _arc_points(stroke: tuple, step: float) -> list[tuple[float, float]]:
    _, cx, cy, rx, ry, a0, a1 = stroke
    count = max(2, math.ceil(abs(a1 - a0) / step))
    angles = (math.radians(a0 + (a1 - a0) * i / count) for i in range(count + 1))
    return [(cx + rx * math.cos(a), cy + ry * math.sin(a)) for a in angles]


def layout(text: str) -> tuple[float, list[tuple[float, list[list[tuple]]]]]:
    """``(width, [(x, strokes), ...])`` of one line, in glyph units.

    A character with no glyph raises ``KeyError`` naming it: a letter missing
    from a drawing is worse than a script that stops.
    """
    x, placed, pending = 0.0, [], False
    for char in text:
        if char == " ":
            x += SPACE
            continue
        width, strokes = GLYPHS[char]
        if pending:
            x += GAP
        placed.append((x, strokes))
        x += width
        pending = True
    return x, placed


def polylines(text: str, step: float = 22.5) -> tuple[float, list[list[tuple[float, float]]]]:
    """``(width, strokes)`` with every arc flattened every ``step`` degrees."""
    width, placed = layout(text)
    out: list[list[tuple[float, float]]] = []
    for dx, strokes in placed:
        for stroke in strokes:
            points: list[tuple[float, float]] = []
            for op in stroke:
                new = _arc_points(op, step) if op[0] == "E" else [(op[1], op[2])]
                for x, y in new:
                    point = (x + dx, y)
                    if not points or math.dist(points[-1], point) > 1e-6:
                        points.append(point)
            out.append(points)
    return width, out


def svg_path(text: str, x: float, baseline: float, size: float) -> tuple[float, str]:
    """``(width, d)``: the line as SVG path data, ``size`` the cap height in px."""
    k = size / CAP
    width, placed = layout(text)
    parts: list[str] = []

    def at(px: float, py: float) -> str:
        return f"{x + px * k:.2f} {baseline - py * k:.2f}"

    for dx, strokes in placed:
        for stroke in strokes:
            for index, op in enumerate(stroke):
                if op[0] != "E":
                    parts.append(f"{'M' if index == 0 else 'L'}{at(op[1] + dx, op[2])}")
                    continue
                _, cx, cy, rx, ry, a0, a1 = op
                points = [
                    (cx + dx + rx * math.cos(math.radians(a)), cy + ry * math.sin(math.radians(a)))
                    for a in (a0, (a0 + a1) / 2.0, a1)
                ]
                parts.append(f"{'M' if index == 0 else 'L'}{at(*points[0])}")
                # Two halves: a full turn is not one SVG arc. Y is flipped, so a
                # counter-clockwise sweep here is SVG's sweep-flag 0.
                flag = 0 if a1 > a0 else 1
                for point in points[1:]:
                    parts.append(f"A{rx * k:.2f} {ry * k:.2f} 0 0 {flag} {at(*point)}")
    return width * k, "".join(parts)


def outline(points: list[tuple[float, float]], width: float) -> list[tuple[float, float]]:
    """One closed contour around a stroke: round ends, round outer corners.

    The inner side of a corner goes through the corner itself, so whatever
    overlaps there winds the same way and a non-zero fill has no hole in it.
    """
    half = width / 2.0

    def arc(centre, start, sweep):
        count = max(1, math.ceil(abs(sweep) / math.radians(18)))
        return [
            (
                centre[0] + half * math.cos(start + sweep * i / count),
                centre[1] + half * math.sin(start + sweep * i / count),
            )
            for i in range(count + 1)
        ]

    contour: list[tuple[float, float]] = []
    for path in (points, points[::-1]):
        headings = [
            math.atan2(b[1] - a[1], b[0] - a[0]) for a, b in zip(path, path[1:], strict=False)
        ]
        right = -math.pi / 2.0
        contour += arc(path[0], headings[0] + right, 0.0)
        for corner, before, after in zip(path[1:-1], headings, headings[1:], strict=False):
            turn = math.remainder(after - before, math.tau)
            if turn >= 0:
                contour += arc(corner, before + right, turn)
            else:
                contour += [*arc(corner, before + right, 0.0), corner]
                contour += arc(corner, after + right, 0.0)
        contour += arc(path[-1], headings[-1] + right, math.pi)
    return contour


def write_font(path, family: str, stroke: float = 1.15) -> None:
    """The glyphs as a WOFF: 1000 units to the em, 700 to the cap height."""
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen

    unit = 700.0 / CAP
    names = {char: f"u{ord(char):04X}" for char in GLYPHS}
    glyphs, metrics = {}, {}
    for char, name in names.items():
        pen = TTGlyphPen(None)
        width, strokes = polylines(char, step=11.25)
        for points in strokes:
            contour = [
                (round((x + GAP / 2.0) * unit), round(y * unit)) for x, y in outline(points, stroke)
            ]
            pen.moveTo(contour[0])
            for point in contour[1:]:
                pen.lineTo(point)
            pen.closePath()
        glyphs[name] = pen.glyph()
        metrics[name] = (round((width + GAP) * unit), 0)
    for name, advance in ((".notdef", 500), ("space", round(SPACE * unit))):
        glyphs[name], metrics[name] = TTGlyphPen(None).glyph(), (advance, 0)
    font = FontBuilder(1000, isTTF=True)
    font.setupGlyphOrder([".notdef", "space", *names.values()])
    font.setupCharacterMap({32: "space", 160: "space"} | {ord(c): n for c, n in names.items()})
    font.setupGlyf(glyphs)
    glyf = font.font["glyf"]
    font.setupHorizontalMetrics(
        {
            n: (advance, glyf[n].xMin if glyf[n].numberOfContours else 0)
            for n, (advance, _) in metrics.items()
        }
    )
    font.setupHorizontalHeader(ascent=900, descent=-300)
    font.setupNameTable({"familyName": family, "styleName": "Regular"})
    font.setupOS2(sTypoAscender=900, sTypoDescender=-300, usWinAscent=950, usWinDescent=300)
    font.setupPost()
    # Rebuilding the same glyphs gives the same bytes: no clock in the file.
    font.font["head"].created = font.font["head"].modified = 0
    font.font.recalcTimestamp = False
    font.font.flavor = "woff"
    font.save(path)
