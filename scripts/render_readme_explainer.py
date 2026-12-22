"""Build the README's explainer: the real sheet as data, then its three.js film.

The scene in ``docs/index.html`` + ``docs/assets/explainer.js`` shows how a
request becomes a checked drawing. Nothing on its sheet is an illustration:

* ``data`` draws the flange-coupling sheet of ``render_readme_mech.py`` with
  the server's own tools on the headless engine, records which call created
  which entity, measures a set of typed requirements on the result with
  ``drawing_verify_requirements``, runs ``drawing_finalize`` and writes the
  linework, the calls and those answers to ``docs/assets/explainer.json``;
* ``film`` opens the page in a headless Chrome, steps its clock frame by frame
  and writes ``docs/assets/explainer.webp`` (what the README shows) and the
  still ``explainer-still.png`` for readers who ask for reduced motion;
* ``brand`` writes the logo and the wordmark, dark and light, and the small
  web font the page sets its words in.

Reproduce (the film needs Chrome or Edge on this machine):

    python scripts/render_readme_explainer.py            # all three
    python scripts/render_readme_explainer.py data       # one of them
    python scripts/render_readme_explainer.py --at 0 7.2 --out frames/

The page loads three.js from a pinned CDN URL, so the film needs the network.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import concurrent.futures
import contextlib
import functools
import http.server
import itertools
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

import iso_lettering  # noqa: E402

ASSETS = ROOT / "docs" / "assets"
DATA = ASSETS / "explainer.json"

#: The layers the scene colours, in the order the page indexes them.
LAYERS = ("GEOMETRY", "HIDDEN", "CENTER", "DIM", "TEXT", "HATCH", "TITLEBLOCK")


# ── data: the sheet, call by call ────────────────────────────────────────────


@contextlib.contextmanager
def _recorded_calls(backend, log: list[dict]):
    """Record, per drawing call, the model-space handles it created.

    ``render_readme_mech.build`` imports its helpers when it runs, so replacing
    the module attributes is enough. Only the outermost call is recorded: a
    parts list drawing its own lines is one ``bom_table``, not forty lines.
    """
    import engineering.mech.annotate as annotate
    import engineering.mech.draw as draw
    import engineering.mech.marks as marks
    import engineering.mech.stdparts as stdparts
    import engineering.sheet.bom as bom
    import engineering.sheet.revision as revision
    import engineering.sheet.titleblock as titleblock
    import server

    targets = [
        (titleblock, "apply_titleblock", "titleblock_apply"),
        (revision, "add_revision", "revision_add"),
        (draw, "draw_part", "mech_part_draw"),
        (draw, "add_view", "mech_view_add"),
        (server, "dimension_linear", "dimension_linear"),
        (server, "dimension_radius", "dimension_radius"),
        (server, "dimension_diameter", "dimension_diameter"),
        (server, "mech_hole_pattern", "mech_hole_pattern"),
        (annotate, "draw_surface_texture", "surface_texture"),
        (marks, "draw_section_line", "section_line"),
        (stdparts, "insert_std_part", "std_part_insert"),
        (bom, "draw_bom_table", "bom_table"),
        (bom, "add_balloon", "balloon_add"),
        (backend, "dimension_auto", "dimension_auto"),
        (backend, "entity_create_text", "entity_create_text"),
        (backend, "entity_create_circle", "entity_create_circle"),
    ]
    depth = 0

    def handles() -> dict[str, None]:
        return dict.fromkeys(e.dxf.handle for e in backend._doc.modelspace())

    def wrap(function, tool):
        @functools.wraps(function)
        async def recorded(*args, **kwargs):
            nonlocal depth
            if depth:
                return await function(*args, **kwargs)
            before = handles()
            depth += 1
            try:
                return await function(*args, **kwargs)
            finally:
                depth -= 1
                log.append({"tool": tool, "handles": [h for h in handles() if h not in before]})

        return recorded

    originals = [(owner, name, getattr(owner, name)) for owner, name, _ in targets]
    try:
        for (owner, name, original), (_, _, tool) in zip(originals, targets, strict=True):
            setattr(owner, name, wrap(original, tool))
        yield
    finally:
        for owner, name, original in originals:
            if owner is backend:
                delattr(owner, name)
            else:
                setattr(owner, name, original)


def _primitives(doc) -> list[dict]:
    """Model space as strokes and fills: ``{handle, width, stroke|fill}``, in mm.

    ezdxf's own renderer resolves blocks, dimensions, linetypes and hatch
    patterns; only the lettering is ours, laid into the box the renderer gave
    the original text so nothing on the sheet moves.
    """
    from ezdxf.addons.drawing import Frontend, RenderContext
    from ezdxf.addons.drawing.backend import Backend
    from ezdxf.math import BoundingBox2d, Vec2

    out: list[dict] = []

    class Recorder(Backend):
        def _stroke(self, points, properties):
            points = [(p.x, p.y) for p in points]
            if len(points) > 1:
                out.append(
                    {
                        "handle": properties.handle,
                        "width": properties.lineweight,
                        "stroke": points,
                    }
                )

        def set_background(self, color):
            pass

        def draw_point(self, pos, properties):
            pass  # the MECH layer's part anchors: data, not ink

        def draw_line(self, start, end, properties):
            self._stroke([start, end], properties)

        def draw_solid_lines(self, lines, properties):
            run: list[Vec2] = []
            for start, end in lines:
                if run and run[-1].isclose(start, abs_tol=1e-6):
                    run.append(end)
                    continue
                self._stroke(run, properties)
                run = [start, end]
            self._stroke(run, properties)

        def draw_path(self, path, properties):
            self._stroke(list(path.flattening(0.02)), properties)

        def draw_filled_paths(self, paths, properties):
            for path in paths:
                self.draw_filled_polygon(path.flattening(0.02), properties)

        def draw_filled_polygon(self, points, properties):
            points = [
                (p.x, p.y) for p in (points.vertices() if hasattr(points, "vertices") else points)
            ]
            out.append({"handle": properties.handle, "width": 0.0, "fill": points})

        def draw_image(self, image_data, properties):
            raise RuntimeError("the explainer sheet holds no image")

        def clear(self):
            out.clear()

    frontend = Frontend(RenderContext(doc), Recorder())
    pipeline = frontend.pipeline
    set_handle, entity = pipeline.set_current_entity_handle, {"handle": ""}

    def track(handle):
        entity["handle"] = handle
        set_handle(handle)

    def draw_text(text, transform, properties, cap_height, dxftype="TEXT"):
        text = text.strip()
        if not text:
            return
        paths = pipeline.text_engine.get_text_glyph_paths(
            text, properties.font or pipeline.default_font_face, cap_height
        )
        box = BoundingBox2d(itertools.chain.from_iterable(p.extents() for p in paths))
        width, strokes = iso_lettering.polylines(text)
        ky = cap_height / iso_lettering.CAP
        kx = min(ky, box.size.x / width) if width else ky
        # Centred in the original's box, so a dimension's text stays on its line.
        x0 = box.center.x - width * kx / 2.0
        for stroke in strokes:
            points = transform.transform_vertices([Vec2(x0 + x * kx, y * ky) for x, y in stroke])
            out.append(
                {
                    "handle": entity["handle"],
                    "width": max(0.25, cap_height / 10.0),
                    "stroke": [(p.x, p.y) for p in points],
                    "text": True,
                }
            )

    pipeline.draw_text, pipeline.set_current_entity_handle = draw_text, track
    frontend.draw_layout(doc.modelspace(), finalize=True)
    return out


def _requirements(sheet: dict) -> dict:
    """What the request asks for, typed: each bound to a feature, none typed as a result."""
    x0, y0, x1, y1 = sheet["end_view"]
    end = [x0, y0, x1, y1]
    sx0, sy0, sx1, sy1 = sheet["section"]
    axis = sheet["axis"]

    def circle(layer="GEOMETRY", **window):
        return {"kind": "predicate", "type": "circle", "layer": layer, "region": end, **window}

    def item(ident, quantity, target, *features, label):
        return {
            "id": ident,
            "quantity": quantity,
            "target": target,
            "features": list(features),
            "provenance": "explicit",
            "source": {"document": "request", "label": label},
        }

    def mm(nominal):
        return {"nominal": float(nominal), "unit": "mm"}

    first, _, third, _ = sheet["holes"]
    bore, rim = circle(radius_min=15.0, radius_max=30.0), circle(radius_min=60.0)
    upper = [sx0, axis, sx1, sy1]
    return {
        "units": "mm",
        "items": [
            item("bore", "diameter", mm(40), bore, label="Ø40 H7 bore"),
            item("rim", "diameter", mm(140), rim, label="Ø140 flange"),
            item("holes", "count", {"exact": 4}, circle(radius_max=10.0), label="four Ø13.5 holes"),
            item(
                "pitch",
                "distance",
                mm(110),
                {"kind": "handle", "handle": first},
                {"kind": "handle", "handle": third},
                label="110 mm pitch circle",
            ),
            item("centred", "concentric", {}, bore, rim, label="bore centred on the flange"),
            item(
                "fillet",
                "radius",
                mm(3),
                {"kind": "predicate", "type": "arc", "layer": "GEOMETRY", "region": upper},
                label="R3 at the step",
            ),
        ],
    }


def _marks(hub: dict) -> dict[str, list]:
    """What each requirement lights up on the sheet: the feature and its value.

    One function per requirement, from the measured value to strokes in sheet
    millimetres: the value shown is the one that was measured, set
    beside the feature it was measured on.
    """
    cx, cy = hub["centre"]
    x0 = hub["section"][0]
    hole_r, pitch_r, start = hub["holes"]
    boss_r, step = hub["boss"]
    fillet = hub["fillet"]

    def arc(x, y, r, a0=0.0, a1=360.0):
        count = max(8, round(abs(a1 - a0) / 5.0))
        angles = (math.radians(a0 + (a1 - a0) * i / count) for i in range(count + 1))
        return [(x + r * math.cos(a), y + r * math.sin(a)) for a in angles]

    def polar(r, degrees):
        a = math.radians(degrees)
        return cx + r * math.cos(a), cy + r * math.sin(a)

    def text(words, x, y, height, degrees=0.0):
        """Lettering centred on a point, turned about it."""
        width, strokes = iso_lettering.polylines(words)
        k, a = height / iso_lettering.CAP, math.radians(degrees)
        out = []
        for stroke in strokes:
            local = [((u - width / 2.0) * k, v * k - height / 2.0) for u, v in stroke]
            out.append(
                [
                    (
                        x + u * math.cos(a) - v * math.sin(a),
                        y + u * math.sin(a) + v * math.cos(a),
                    )
                    for u, v in local
                ]
            )
        return out

    first, third = polar(pitch_r, start), polar(pitch_r, start + 180.0)
    turns = [start + 90.0 * i for i in range(4)]
    corner = (x0 + step - fillet, cy + boss_r + fillet)
    return {
        "bore": lambda v: [arc(cx, cy, hub["bore"]), *text(f"Ø{v:.3f}", cx - 44.5, cy + 6.5, 7.0)],
        "rim": lambda v: [arc(cx, cy, hub["flange"][0]), *text(f"Ø{v:.3f}", cx - 77, cy, 7.0, 90)],
        "holes": lambda v: [
            stroke
            for i, a in enumerate(turns[: round(v)])
            for stroke in (arc(*polar(pitch_r, a), hole_r), *text(str(i + 1), *polar(66, a), 5.6))
        ],
        "pitch": lambda v: [
            [first, third],
            *(
                [polar(sign * (pitch_r - 6.0), start + d), tip]
                for sign, tip in ((1, first), (-1, third))
                for d in (-1.6, 1.6)
            ),
            *text(f"{v:.3f}", *polar(36.5, start + 9.0), 6.0, start),
        ],
        "centred": lambda v: [
            [(cx - 7, cy), (cx + 7, cy)],
            [(cx, cy - 7), (cx, cy + 7)],
            arc(cx, cy, 3.2),
            *text(f"{v:.3f}", cx, cy - 12.0, 4.6),
        ],
        "fillet": lambda v: [
            arc(*corner, fillet, -90.0, 0.0),
            arc(*corner, 7.5),
            *text(f"R{v:.3f}", corner[0] - 26.0, corner[1] + 9.0, 7.0),
        ],
    }


async def _build() -> dict:
    os.environ["AUTOCAD_MCP_BACKEND"] = "ezdxf"
    import render_readme_mech as mech

    import server
    from backends.ezdxf_backend import EzdxfBackend

    backend = EzdxfBackend()
    await backend.connect()
    calls: list[dict] = []
    try:
        with _recorded_calls(backend, calls):
            summary = await mech.build(backend)
        if summary["issues"]:
            raise SystemExit(f"drawing_critique found {summary['issue_list']}")
        doc = backend._doc
        layer_of = {e.dxf.handle: e.dxf.layer for e in doc.modelspace()}
        # An INSERT's visible attributes are drawn under their own handles.
        owner = {
            a.dxf.handle: e.dxf.handle for e in doc.modelspace().query("INSERT") for a in e.attribs
        }
        circles = [e for e in doc.modelspace() if e.dxftype() == "CIRCLE"]
        rim = max((c for c in circles if c.dxf.layer == "GEOMETRY"), key=lambda c: c.dxf.radius)
        cx, cy = rim.dxf.center.x, rim.dxf.center.y
        holes = sorted(
            (c for c in circles if math.isclose(c.dxf.radius, mech.HOLE_D / 2.0)),
            key=lambda c: math.atan2(c.dxf.center.y - cy, c.dxf.center.x - cx),
        )
        view = next(c for c in calls if c["tool"] == "mech_view_add")
        ends = [
            point
            for e in doc.modelspace()
            if e.dxf.handle in set(view["handles"]) and e.dxftype() == "LINE"
            if e.dxf.layer == "GEOMETRY"
            for point in (e.dxf.start, e.dxf.end)
        ]
        section = [
            min(p.x for p in ends),
            min(p.y for p in ends),
            max(p.x for p in ends),
            max(p.y for p in ends),
        ]
        sheet = {
            "end_view": [cx - 72.0, cy - 72.0, cx + 72.0, cy + 72.0],
            "section": [section[0] - 1.0, section[1] - 1.0, section[2] + 1.0, section[3] + 1.0],
            "axis": (section[1] + section[3]) / 2.0,
            "holes": [c.dxf.handle for c in holes],
        }
        report = await server.drawing_verify_requirements(
            requirements=_requirements(sheet), ctx=mech._Ctx(backend)
        )
        mech.SAVE_PATH.parent.mkdir(parents=True, exist_ok=True)
        final = await server.drawing_finalize(save_path=str(mech.SAVE_PATH), ctx=mech._Ctx(backend))
        primitives = _primitives(doc)
    finally:
        await backend.disconnect()

    call_of = {h: i for i, call in enumerate(calls) for h in call["handles"]}
    strokes, fills = [], []
    for primitive in primitives:
        handle = owner.get(primitive["handle"], primitive["handle"])
        layer = layer_of[handle]
        if layer not in LAYERS:
            raise SystemExit(f"layer {layer} (entity {handle}) has no colour in the scene")
        points = primitive.get("stroke") or primitive["fill"]
        flat = [round(v * 100) for point in points for v in point]
        head = [call_of[handle], LAYERS.index(layer)]
        if "stroke" in primitive:
            kind = 1 if primitive.get("text") else 0
            strokes.append([*head, kind, round(primitive["width"] * 100), *flat])
        else:
            fills.append([*head, *flat])
    rows = [
        {
            "id": row["id"],
            "label": row["source"]["label"],
            "measured": (row["measured"] or {}).get("value"),
            "status": row["status"],
        }
        for row in report["rows"]
    ]
    failed = [row for row in rows if row["status"] != "pass"]
    if failed:
        raise SystemExit(f"drawing_verify_requirements did not pass: {failed}")
    hub = {
        "centre": [round(cx, 3), round(cy, 3)],
        "section": [round(v, 3) for v in section],
        "bore": mech.BORE / 2.0,
        "boss": [mech.BOSS_D / 2.0, mech.BOSS_L],
        "flange": [mech.FLANGE_D / 2.0, mech.FLANGE_L],
        "fillet": mech.FILLET_R,
        "holes": [mech.HOLE_D / 2.0, mech.PCD / 2.0, mech.HOLES["start_angle"]],
    }
    marks = _marks(hub)
    order = [item["id"] for item in _requirements(sheet)["items"]]
    rows.sort(key=lambda row: order.index(row["id"]))
    for row in rows:
        strokes_of_row = marks[row["id"]](row["measured"])
        row["marks"] = [[round(v * 100) for p in stroke for v in p] for stroke in strokes_of_row]
    return {
        "source": "scripts/render_readme_explainer.py data",
        "sheet": mech.SHEET[2:],
        "layers": LAYERS,
        "calls": [call["tool"] for call in calls],
        "strokes": strokes,
        "fills": fills,
        "hub": hub,
        "results": {
            "entities": summary["entities"],
            "issues": summary["issues"],
            "score": final["score"]["score"],
            "requirements": rows,
        },
    }


def write_data() -> dict:
    data = asyncio.run(_build())
    DATA.write_text(
        json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8"
    )
    return {
        "file": DATA.relative_to(ROOT).as_posix(),
        "bytes": DATA.stat().st_size,
        "calls": len(data["calls"]),
        "strokes": len(data["strokes"]),
        "fills": len(data["fills"]),
        **data["results"],
    }


# ── film: the page, frame by frame ───────────────────────────────────────────

WIDTH, HEIGHT = 1280, 640
BROWSERS = (
    "chrome",
    "google-chrome",
    "chromium",
    "msedge",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
)


#: The longest one answer of the browser may take before the run stops, in seconds.
PATIENCE = 40.0


class _Session:
    """One DevTools protocol connection: to the browser, or to a page in it."""

    def __init__(self, socket_url: str):
        from websockets.sync.client import connect

        # No keepalive pings: a page busy with a frame answers late, and
        # ``call`` has a limit of its own.
        self._socket = connect(socket_url, max_size=None, ping_interval=None)
        self._ids = itertools.count(1)

    def call(self, method: str, **params):
        ident = next(self._ids)
        self._socket.send(json.dumps({"id": ident, "method": method, "params": params}))
        deadline = time.monotonic() + PATIENCE
        while True:
            try:
                message = json.loads(self._socket.recv(max(0.0, deadline - time.monotonic())))
            except TimeoutError:
                raise SystemExit(f"{method}: no answer in {PATIENCE:g} s") from None
            if message.get("id") == ident:
                if "error" in message:
                    raise SystemExit(f"{method}: {message['error']}")
                return message["result"]


class _Page(_Session):
    """One browser window, already showing the scene."""

    def __init__(self, socket_url: str, url: str, scale: int):
        super().__init__(socket_url)
        self.call(
            "Emulation.setDeviceMetricsOverride",
            width=WIDTH,
            height=HEIGHT,
            deviceScaleFactor=scale,
            mobile=False,
        )
        self.call("Page.navigate", url=url)
        deadline = time.monotonic() + PATIENCE
        while not self.value("window.duration || 0"):
            if time.monotonic() > deadline:
                raise SystemExit(f"{url} did not start: {self.value('document.body.innerText')}")
            time.sleep(0.1)

    def value(self, expression: str):
        answer = self.call("Runtime.evaluate", expression=expression, returnByValue=True)
        if "exceptionDetails" in answer:
            raise SystemExit(f"{expression}: {answer['exceptionDetails']}")
        return answer["result"].get("value")

    def frame(self, seconds: float) -> bytes:
        self.value(f"seek({seconds})")
        shot = self.call("Page.captureScreenshot", format="png", optimizeForSpeed=True)
        return base64.b64decode(shot["data"])


def _devtools(port_file: Path) -> list[str]:
    """The port and the socket path Chrome writes down once it listens."""
    deadline = time.monotonic() + PATIENCE
    while time.monotonic() < deadline:
        # Not there yet, or still locked by Chrome writing it.
        with contextlib.suppress(OSError):
            written = port_file.read_text().split()
            if len(written) == 2:
                return written
        time.sleep(0.05)
    raise SystemExit(f"the browser did not open its DevTools port in {PATIENCE:g} s")


@contextlib.contextmanager
def _pages(count: int, scale: int = 2):
    """``count`` browser windows showing the page, served from ``docs/``."""
    browser = next((found for name in BROWSERS if (found := shutil.which(name))), None)
    if browser is None:
        raise SystemExit("the film needs Chrome or Edge")

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *_args):
            pass

    handler = functools.partial(Quiet, directory=str(ROOT / "docs"))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/index.html?capture"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
        process = subprocess.Popen(
            [
                browser,
                "--headless=new",
                "--remote-debugging-port=0",
                "--remote-allow-origins=*",
                f"--user-data-dir={profile}",
                "--disable-backgrounding-occluded-windows",
                "--disable-renderer-backgrounding",
                "--hide-scrollbars",
                "--disable-lcd-text",
                "--force-color-profile=srgb",
                "about:blank",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            port, path = _devtools(Path(profile) / "DevToolsActivePort")
            tools = _Session(f"ws://127.0.0.1:{port}{path}")
            # A window each: a tab standing behind another one may wait minutes for a frame.
            sockets = [
                f"ws://127.0.0.1:{port}/devtools/page/{made['targetId']}"
                for _ in range(count)
                if (made := tools.call("Target.createTarget", url="about:blank", newWindow=True))
            ]
            with concurrent.futures.ThreadPoolExecutor(count) as pool:
                yield list(pool.map(lambda socket: _Page(socket, url, scale), sockets))
        finally:
            process.terminate()
            process.wait(timeout=20)
            server.shutdown()


def shoot(times: list[float], folder: Path, windows: int = 6) -> list[Path]:
    """The page at each of ``times``, one PNG each, several windows at once."""
    folder.mkdir(parents=True, exist_ok=True)
    paths = [folder / f"{i:04}.png" for i in range(len(times))]
    windows = min(windows, len(times))
    with _pages(windows) as pages, concurrent.futures.ThreadPoolExecutor(windows) as pool:

        def reel(n: int) -> None:
            for i in range(n, len(times), windows):
                paths[i].write_bytes(pages[n].frame(times[i]))

        list(pool.map(reel, range(windows)))
    return paths


FPS = 15
#: The film as the README shows it: under PyPI's 5 MB limit for an image.
FILM_WIDTH, FILM_QUALITY = 1120, 66
FILM = ASSETS / "explainer.webp"
STILL = ASSETS / "explainer-still.png"


def write_film() -> dict:
    """The README's animation, and its first frame for readers who want no motion."""
    from PIL import Image

    with _pages(1) as (page,):
        seconds = page.value("duration")
    count = round(seconds * FPS)

    def scaled(path: Path):
        with Image.open(path) as frame:
            return frame.convert("RGB").resize(
                (FILM_WIDTH, FILM_WIDTH * HEIGHT // WIDTH), Image.Resampling.LANCZOS
            )

    with tempfile.TemporaryDirectory() as folder:
        # Shot at twice the size and scaled down: thin lines stay thin and calm.
        paths = shoot([i / FPS for i in range(count)], Path(folder), windows=8)
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            frames = list(pool.map(scaled, paths))
    frames[0].quantize(256, dither=Image.Dither.NONE).save(STILL, optimize=True)
    ends = [round((i + 1) * 1000 / FPS) for i in range(count)]
    frames[0].save(
        FILM,
        save_all=True,
        append_images=frames[1:],
        duration=[end - start for start, end in zip([0, *ends], ends, strict=False)],
        loop=0,
        quality=FILM_QUALITY,
        method=4,
        # A whole frame every second: without one, erased lines leave a faint trace.
        kmin=FPS - 1,
        kmax=FPS,
    )
    return {
        "frames": count,
        "seconds": seconds,
        **{path.name: path.stat().st_size for path in (FILM, STILL)},
    }


# ── brand: the mark, the wordmark and the lettering ──────────────────────────

#: Ink, amber (what is dimensioned) and sky (what drives it), per background.
THEMES = {
    "dark": ("#e8edf2", "#fbbf24", "#38bdf8"),
    "light": ("#1f2933", "#e59300", "#0284c7"),
}


def _mark(ink: str, amber: str, sky: str) -> str:
    """Drafting dividers standing as an A; the crossbar is the dimension they take.

    Drawn in a 256 square: the hinge at (128, 40), the points on y = 246.
    """
    hinge_x, hinge_y, spread, foot = 128.0, 40.0, 92.0, 246.0
    length = math.hypot(spread, foot - hinge_y)
    ux, uy = spread / length, (foot - hinge_y) / length

    def leg(side: int) -> str:
        def at(along: float, across: float) -> str:
            x = hinge_x + side * (ux * along + uy * across)
            return f"{x:.1f} {hinge_y + uy * along - ux * across:.1f}"

        shoulder, knee = 27.0, length - 40.0
        outline = [(shoulder, 14.5), (knee, 12), (length, 0), (knee, -12), (shoulder, -14.5)]
        return "M" + "L".join(at(*point) for point in outline) + "Z"

    y = 170.0
    # Half the opening between the legs' inner edges at the crossbar.
    half = (y - hinge_y) * ux / uy - 13.6 / uy
    left, right = hinge_x - half, hinge_x + half
    arrows = "".join(
        f"M{tip:.1f} {y:g}L{tip + turn * 32:.1f} {y - 12:g}V{y + 12:g}Z"
        for tip, turn in ((left, 1), (right, -1))
    )
    return (
        f'<path d="{leg(-1)}{leg(1)}" fill="{ink}" stroke="{ink}" stroke-width="3" '
        f'stroke-linejoin="round"/>'
        f'<path d="M{left + 30:.1f} {y:g}H{right - 30:.1f}" stroke="{amber}" stroke-width="9"/>'
        f'<path d="{arrows}" fill="{amber}"/>'
        f'<circle cx="{hinge_x:g}" cy="{hinge_y:g}" r="24" fill="none" stroke="{sky}" '
        f'stroke-width="11"/>'
        f'<circle cx="{hinge_x:g}" cy="{hinge_y:g}" r="7" fill="{sky}"/>'
    )


def write_brand() -> dict:
    title = "AutoCAD MCP Pro"
    written = []
    for theme, colors in THEMES.items():
        mark = _mark(*colors)
        logo = ASSETS / f"logo-{theme}.svg"
        logo.write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" role="img" '
            f'aria-label="{title}">{mark}</svg>\n',
            encoding="utf-8",
            newline="\n",
        )
        width, letters = iso_lettering.svg_path(title, 132.0, 103.0, 62.0)
        wordmark = ASSETS / f"wordmark-{theme}.svg"
        wordmark.write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {132 + width + 8:.0f} 128" '
            f'role="img" aria-label="{title}"><g transform="scale(0.5)">{mark}</g>'
            f'<path d="{letters}" fill="none" stroke="{colors[0]}" stroke-width="7.6" '
            f'stroke-linecap="round" stroke-linejoin="round"/></svg>\n',
            encoding="utf-8",
            newline="\n",
        )
        written += [logo, wordmark]
    font = ASSETS / "iso-lettering.woff"
    iso_lettering.write_font(font, "ISO 3098 B")
    return {path.name: path.stat().st_size for path in (*written, font)}


STEPS = {"brand": write_brand, "data": write_data, "film": write_film}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("what", nargs="*", help=f"any of {', '.join(STEPS)}; all by default")
    parser.add_argument("--at", type=float, nargs="+", help="only shoot these seconds")
    parser.add_argument("--out", type=Path, help="with --at: the folder for the frames")
    args = parser.parse_args()
    if args.at:
        for path in shoot(args.at, args.out):
            print(path)
        return 0
    if unknown := set(args.what) - set(STEPS):
        parser.error(f"unknown step {', '.join(sorted(unknown))}")
    for name, step in STEPS.items():
        if name in args.what or not args.what:
            print(name, json.dumps(step(), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
