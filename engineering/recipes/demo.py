"""``autocad-mcp try``: a guided first drawing on the headless engine (AC12).

A demo is a part model plus the source requirements a delivery must meet. It
runs in-process: the server's own ``mcp`` instance behind a ``fastmcp.Client``,
the ``dimensioned_part_delivery`` recipe through :func:`run_recipe`, and the
bundle the recipe's delivery writes - ``drawing.dxf``, ``manifest.json``,
``acceptance.json`` and, with the ``pdf`` extra (matplotlib), ``drawing.pdf``
and ``preview.png``. A format whose extra is missing is dropped and named in
``missing_extras``; it never fails the run.
"""

from __future__ import annotations

import asyncio
import copy
import importlib
import os
from pathlib import Path
from typing import Any

from engineering.recipes.catalog import get_recipe, run_recipe

__all__ = ["DEMOS", "FORMAT_EXTRAS", "run_demo"]

RECIPE_ID = "dimensioned_part_delivery"

#: Each delivery format and the extra that installs what writes it.
FORMAT_EXTRAS: dict[str, str | None] = {"dxf": None, "pdf": "pdf", "png": "pdf"}
#: The module each extra brings.
_EXTRA_MODULES: dict[str, str] = {"pdf": "matplotlib"}

#: The demos, by name: ``title``, the ``spec`` for ``mech_part_draw``, the views
#: it draws, and the ``requirements`` ``drawing_verify_requirements`` measures.
#: The bolt circle's side view also carries its pitch circle under the same
#: feature tag, so the four holes are counted by geometry (the visible circles
#: smaller than the bore), not by the tag.
DEMOS: dict[str, dict[str, Any]] = {
    "flange": {
        "title": "A cast-iron flange: Ø90 x 15, Ø40 bore, 4 x Ø13.5 on a Ø65 pitch circle.",
        "spec": {
            "kind": "revolved",
            "name": "FLANGE",
            "material": "cast_iron",
            "segments": [{"length": 15.0, "d_outer": 90.0, "d_inner": 40.0}],
            "features": [
                {
                    "kind": "hole_circle",
                    "id": "bolts",
                    "x": 7.5,
                    "pcd": 65.0,
                    "count": 4,
                    "diameter": 13.5,
                    "start_angle": 45.0,
                }
            ],
        },
        "views": ["front", "side"],
        "requirements": {
            "units": "mm",
            "items": [
                {
                    "id": "C1",
                    "quantity": "count",
                    "target": {"exact": 4},
                    "features": [
                        {
                            "kind": "predicate",
                            "type": "circle",
                            "layer": "GEOMETRY",
                            "radius_max": 15.0,
                        }
                    ],
                    "provenance": "explicit",
                    "source": {"document": "demo-flange", "label": "4 x Ø13.5 bolt holes"},
                },
                {
                    "id": "D1",
                    "quantity": "diameter",
                    "target": {"nominal": 90.0, "unit": "mm"},
                    "features": [
                        {
                            "kind": "predicate",
                            "type": "circle",
                            "layer": "GEOMETRY",
                            "radius_min": 30.0,
                        }
                    ],
                    "provenance": "explicit",
                    "source": {"document": "demo-flange", "label": "Ø90 outside"},
                },
                {
                    "id": "D2",
                    "quantity": "diameter",
                    "target": {"nominal": 40.0, "unit": "mm"},
                    "features": [
                        {
                            "kind": "predicate",
                            "type": "circle",
                            "layer": "GEOMETRY",
                            "radius_min": 15.0,
                            "radius_max": 30.0,
                        }
                    ],
                    "provenance": "explicit",
                    "source": {"document": "demo-flange", "label": "Ø40 bore"},
                },
            ],
        },
    },
}


def _extra_installed(extra: str) -> bool:
    try:
        importlib.import_module(_EXTRA_MODULES[extra])
    except ImportError:
        return False
    return True


def _plan_formats(formats: tuple[str, ...] | None) -> tuple[list[str], list[str]]:
    """``(formats to write, missing extras)``; an unknown format is refused."""
    wanted = list(FORMAT_EXTRAS) if formats is None else list(dict.fromkeys(formats))
    unknown = [f for f in wanted if f not in FORMAT_EXTRAS]
    if unknown:
        raise ValueError(f"unknown format(s) {unknown}; known: {', '.join(FORMAT_EXTRAS)}")
    writable: list[str] = []
    missing: list[str] = []
    for fmt in wanted:
        extra = FORMAT_EXTRAS[fmt]
        if extra is None or _extra_installed(extra):
            writable.append(fmt)
        elif extra not in missing:
            missing.append(extra)
    return writable, missing


def _recipe_for(demo: dict) -> dict:
    """The recipe, its part step drawing the views the demo's requirements read."""
    recipe = get_recipe(RECIPE_ID)
    for step in recipe["steps"]:
        if step["tool"] == "mech_part_draw":
            step["args"]["views"] = list(demo["views"])
    return recipe


async def _run(demo: dict, inputs: dict) -> dict:
    from fastmcp import Client

    server = importlib.import_module("server")
    async with Client(server.mcp) as client:

        async def call(tool: str, args: dict):
            return (await client.call_tool(tool, args)).structured_content

        return await run_recipe(_recipe_for(demo), inputs, call)


def run_demo(name: str, out_dir: Path, *, formats: tuple[str, ...] | None = None) -> dict:
    """Draw demo ``name`` headlessly and deliver it into ``out_dir`` (new or empty).

    Returns ``{ok, demo, out_dir, files, acceptance: {passed, total},
    missing_extras}``, plus ``failed`` (the steps and postconditions that did
    not hold) when ``ok`` is false. An unknown name raises ``ValueError``
    naming the demos. ``AUTOCAD_MCP_BACKEND`` is ``ezdxf`` for the run and put
    back after it.
    """
    if name not in DEMOS:
        raise ValueError(f"unknown demo {name!r}; demos: {', '.join(DEMOS)}")
    demo = copy.deepcopy(DEMOS[name])
    out = Path(out_dir).resolve()
    writable, missing = _plan_formats(formats)
    inputs = {
        "spec": demo["spec"],
        "requirements": demo["requirements"],
        "output_dir": str(out),
        "formats": writable,
    }
    previous = os.environ.get("AUTOCAD_MCP_BACKEND")
    os.environ["AUTOCAD_MCP_BACKEND"] = "ezdxf"
    try:
        run = asyncio.run(_run(demo, inputs))
    finally:
        if previous is None:
            os.environ.pop("AUTOCAD_MCP_BACKEND", None)
        else:
            os.environ["AUTOCAD_MCP_BACKEND"] = previous
    verify = run["bindings"].get("verify") or {}
    rows = verify.get("rows") or []
    result = {
        "ok": bool(run["ok"]),
        "demo": name,
        "out_dir": str(out),
        "files": sorted(p.name for p in out.iterdir() if p.is_file()) if out.is_dir() else [],
        "acceptance": {
            "passed": sum(1 for row in rows if row.get("status") == "pass"),
            "total": len(rows),
        },
        "missing_extras": missing,
    }
    if not result["ok"]:
        result["failed"] = [row for row in run["steps"] if not row["ok"]] + [
            row for row in run["postconditions"] if not row["ok"]
        ]
    return result
