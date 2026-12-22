<div align="center">

<h1>
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/U-C4N/Autocad-MCP/main/docs/assets/wordmark-dark.svg">
  <img src="https://raw.githubusercontent.com/U-C4N/Autocad-MCP/main/docs/assets/wordmark-light.svg" alt="AutoCAD MCP Pro" width="560">
</picture>
</h1>

**Production-grade AutoCAD automation for AI agents.**<br>
Ask for a drawing. The agent draws it with engineering tools, measures it, and hands you the file.<br>
Live in AutoCAD on Windows, or headless on DXF files anywhere.

[![X: @UEdizaslan](https://img.shields.io/badge/X-%40UEdizaslan-000000?logo=x&logoColor=white)](https://x.com/UEdizaslan)
[![Discord](https://img.shields.io/badge/Discord-join%20the%20server-5865F2?logo=discord&logoColor=white)](https://discord.gg/5yjk9Bb5N)
[![CI](https://github.com/U-C4N/Autocad-MCP/actions/workflows/ci.yml/badge.svg)](https://github.com/U-C4N/Autocad-MCP/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/autocad-mcp-pro?color=1f6feb&label=PyPI&logo=pypi&logoColor=white)](https://pypi.org/project/autocad-mcp-pro/)
[![Downloads](https://img.shields.io/pypi/dm/autocad-mcp-pro?color=8957e5&label=downloads)](https://pypi.org/project/autocad-mcp-pro/)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-1f6feb?logo=python&logoColor=white)](https://github.com/U-C4N/Autocad-MCP/blob/main/pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-3fb950)](https://github.com/U-C4N/Autocad-MCP/blob/main/LICENSE)

[Install](#install) · [Gallery](#what-it-draws) · [How it works](#how-it-works) · [Tools](#what-you-get) · [Engines](#the-two-engines) · [Evidence](#evidence) · [Limits](#what-this-release-is-bad-at) · [Configuration](#configuration) · [Changelog](https://github.com/U-C4N/Autocad-MCP/blob/main/CHANGELOG.md)

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="https://raw.githubusercontent.com/U-C4N/Autocad-MCP/main/docs/assets/explainer-still.png">
  <img src="https://raw.githubusercontent.com/U-C4N/Autocad-MCP/main/docs/assets/explainer.webp" alt="A 16-second film. Someone asks for a flange coupling, and one tool call after another draws the A3 sheet. The steel part stands on its own front view, is cut along A-A, rolls over and leaves its hatched section on the paper. Dimensions, bolt holes, fasteners, a title block and a parts list follow. Then six requirements are measured on the geometry, the critique finds 0 issues and the sheet scores 100." width="960">
</picture>

<sub>The request is an example; the sheet is real. The server's own tools drew all 253 entities of it, <code>drawing_verify_requirements</code> measured the six requirements on the geometry, and <code>drawing_critique</code> found nothing to fix. In a clone of this repository, <code>python scripts/render_readme_explainer.py</code> rebuilds the drawing and this three.js film. To turn the part yourself, run <code>python -m http.server -d docs</code> there and open <code>localhost:8000</code>.</sub>

</div>

> **v1.9 release snapshot:** 260 tools · 13 resources · 5 prompt templates · 7945 collected tests.
> A client is shown six of the tools, for about 1,000 prompt tokens instead of 60,000. It finds the rest by searching, and can call every one by name ([how that works](https://github.com/U-C4N/Autocad-MCP/blob/main/docs/tools.md#what-listing-the-catalogue-costs)).

## Install

```bash
pip install "autocad-mcp-pro[com,pdf,office]"
autocad-mcp try flange      # draws and delivers a demo part; no AutoCAD needed
```

Then add the server to Claude Desktop, Cursor or any other MCP client:

```json
{
  "mcpServers": {
    "autocad": {
      "command": "autocad-mcp",
      "env": { "ALLOWED_PATHS": "C:\\Users\\you\\Documents\\AutoCAD" }
    }
  }
}
```

On Windows it drives AutoCAD: it attaches to the running one, or starts it. On macOS and Linux it edits DXF files without AutoCAD, and `AUTOCAD_MCP_BACKEND=ezdxf` does the same on Windows. The extras are optional:

| Extra | Adds | For |
|---|---|---|
| *(none)* | `fastmcp`, `ezdxf`, `pydantic` | Headless DXF on any OS, **without rendering** |
| `[com]` | `pywin32`, `Pillow` | Live AutoCAD and window capture |
| `[pdf]` | `matplotlib` | PDF export and headless PNG |
| `[office]` | `openpyxl` | XLSX workbooks; CSV always works |
| `[full]` | everything above | Development and CI |

### As a Claude Code plugin

```bash
claude plugin marketplace add U-C4N/Autocad-MCP
claude plugin install autocad-mcp-pro@autocad-mcp
```

This installs the server together with a skill that teaches the agent the measured workflow. It runs `uvx --from "autocad-mcp-pro[com,pdf,office]==1.9.0" autocad-mcp`, so it needs [uv](https://docs.astral.sh/uv/). [`plugin/README.md`](https://github.com/U-C4N/Autocad-MCP/blob/main/plugin/README.md) has the details.

### Diagnose your setup

```bash
autocad-mcp doctor             # one row per check, each problem with its fix
autocad-mcp doctor --live      # also attaches to a running AutoCAD, read-only
autocad-mcp doctor --redact    # hides your user name and home folder: safe to paste into an issue
autocad-mcp doctor --json      # the same report for a script
```

It checks Python and the extras, your AutoCAD installs, the environment variables and the config files of your MCP clients, and writes nothing.

## What it draws

<table>
<tr>
<td width="50%" valign="top">
<img src="https://raw.githubusercontent.com/U-C4N/Autocad-MCP/main/docs/assets/autocad-mcp-showcase.png" alt="A3 sheet of a module-6, 24-tooth spur gear with a keyed bore, its hatched section A-A, six dimensions, a gear-data note and an ISO 7200 title block" width="440"><br>
<b>A spur gear.</b> Involute flanks, a DIN 6885 keyway, and a Ø40 H7 bore whose limits come from the ISO 286 tables.
</td>
<td width="50%" valign="top">
<img src="https://raw.githubusercontent.com/U-C4N/Autocad-MCP/main/docs/assets/mech-showcase.png" alt="A3 sheet of a flange coupling: the hub's end view with four bolt holes, its hatched section A-A, a keyed shaft, four bolts and nuts, and a parts list with balloons" width="440"><br>
<b>A flange coupling.</b> Two part models, eight ISO fasteners as blocks, and a parts list read off the drawing.
</td>
</tr>
<tr>
<td width="50%" valign="top">
<img src="https://raw.githubusercontent.com/U-C4N/Autocad-MCP/main/docs/assets/arch-showcase.png" alt="A2 apartment plan at 1:50: brick walls, five labelled rooms, doors, windows, a stair, furniture, a grid, dimension chains and three schedules" width="440"><br>
<b>An apartment plan.</b> Five rooms whose areas are measured off the walls, never typed, with door, window and room schedules.
</td>
<td width="50%" valign="top">
<img src="https://raw.githubusercontent.com/U-C4N/Autocad-MCP/main/docs/assets/pid-showcase.png" alt="A3 P&ID: a feed tank, two pumps, a cooler and a reactor joined by numbered lines, with three control loops and four off-page connectors" width="440"><br>
<b>A P&ID from one call.</b> Numbered lines routed round the symbols, three control loops, four off-page connectors.
</td>
</tr>
</table>

No sheet here was touched by hand. Each comes back from the critique with 0 issues and scores 100. [The gallery](https://github.com/U-C4N/Autocad-MCP/blob/main/docs/gallery.md) shows them full size, with the symbol catalogue and the command that rebuilds each one.

## How it works

<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/U-C4N/Autocad-MCP/main/docs/assets/loop-dark.svg">
  <img src="https://raw.githubusercontent.com/U-C4N/Autocad-MCP/main/docs/assets/loop-light.svg" alt="The workflow: drawing_preflight, drawing_plan, mech_part_draw or another generator, drawing_verify_requirements on the document, drawing_critique with drawing_refine back to the drawing, drawing_deliver measured again on the file, and drawing_verify_requirements later. Rules: nothing invented, measured on the geometry, refused by name." width="900">
</picture>

</div>

The agent does not place lines from memory. It asks for a part, a wall or a pipe run, and the server works out the geometry, the layers and the views.

Then the drawing is measured. Each requirement from your brief is bound to the feature it describes, and the answer is **pass**, **fail**, **unknown** or **ambiguous**, never a guess. A good drafting score is not an acceptance: when you deliver with requirements, one that does not pass blocks the delivery, and the exported file is reopened and measured again.

Edits are held to the same standard. A batch that fails is rolled back, a preview applies only to the revision it was made on, and headless undo still works after a restart.

## What you get

| Area | What the agent can do |
|---|---|
| **Drafting** | Lines, polylines, hatches, blocks, tables, leaders, trim, fillet and chamfer. `entity_modify_where` restyles everything a filter matches, and `cad_batch` runs a whole list of steps in one call |
| **Dimensions** | ISO 129 dimensions with tolerances, ISO 286 fits (`fit="H7"`), GD&T frames, surface texture and weld symbols. `dimension_auto` dimensions a whole part at once |
| **Mechanical** | One part model gives front, side, top, section and detail views. ISO bolts, nuts and bearings as blocks, involute gears, keyways, parts nested on stock sheets |
| **Architecture** | Walls that join up and host their doors and windows, stairs, measured rooms, schedules and grids, labelled in English or Turkish |
| **P&ID** | 43 ISO 10628-2 / ISA-5.1 symbols with ports, lines routed round obstacles, instrument, line and equipment lists, and checks across the sheets of a project |
| **Sheets and delivery** | ISO 5457 frames, ISO 7200 title blocks, parts lists with balloons, page setups and templates. DXF, DWG, PDF and PNG |
| **Other people's drawings** | Units, layers, tags and rooms read from an unknown file, scale checks, revision diffs, pipe and cable takeoffs into a workbook |
| **Checking** | A critique that names what it did not check, repairs for what it can fix, typed requirements, a 0–100 score |
| **Safety** | Exact previews, checkpoints, a history of every call, a read-only mode, path limits, tool allow and deny lists |

<sub>The specialist tools come in packs: <code>TOOL_PACKS=core,mech</code> shows a mechanical office only what it needs. The 13 resources cost nothing in the tool budget; among them are <code>critique/focuses</code>, <code>standards/coverage</code> and the ready-made task recipes in <code>recipes/index</code>.</sub>

[Every area in full](https://github.com/U-C4N/Autocad-MCP/blob/main/docs/tools.md), with the gear sheet as a list of tool calls.

## The two engines

<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/U-C4N/Autocad-MCP/main/docs/assets/architecture-dark.svg">
  <img src="https://raw.githubusercontent.com/U-C4N/Autocad-MCP/main/docs/assets/architecture-light.svg" alt="How a call travels: an MCP client calls the FastMCP server; the call passes the middleware and the tool layer to the typed contract, which one engine implements, COM for live AutoCAD or ezdxf for headless DXF; the operation journal, checkpoints, lineage records and save markers live in the state folder." width="900">
</picture>

</div>

| | Live AutoCAD (COM) | Headless DXF (ezdxf) |
|---|---|---|
| **Runs on** | Windows with AutoCAD | Any OS, no AutoCAD |
| **Works on** | The drawing open on your screen | DXF files, and DWG through the ODA File Converter or `accoreconsole` |
| **Undo** | AutoCAD's own, plus checkpoints | Checkpoints that survive a restart |
| **Pictures and PDF** | AutoCAD's window and plotter | Matplotlib, with the `[pdf]` extra |
| **Only here** | 3D solids, AutoLISP, raw commands, preferences, prompts to the operator | Revision clouds, wipeouts, boundary tracing, typed hatch edges |

Both implement one typed contract. What an engine cannot do it refuses by name, with the reason, and `system_capabilities` lists it at runtime. The live side is checked on a real seat: all fourteen live smoke scripts passed (AutoCAD 2026, release 1.8.0), and their results are [committed](https://github.com/U-C4N/Autocad-MCP/blob/main/benchmarks/results/live/1.8.0/matrix.json). [The full comparison](https://github.com/U-C4N/Autocad-MCP/blob/main/docs/engines.md).

## What's new in 1.9

- **`autocad-mcp doctor` and `autocad-mcp try`** check a setup, then prove it with a demo part.
- **`for_each` in `cad_batch`** runs one step over a list, so marking every circle on a layer is one call.
- **Errors suggest the next call.** The common refusals carry `next`: the tool to call and the arguments to change.
- **`drawing_critique(trace=True)`** names the call that drew the faulty entity.
- **`lift_to_model`** turns the parallel lines of somebody else's plan into walls. **`markup_ingest`** brings red pen from a photo back onto the sheet.
- **Evidence for each tool.** On live AutoCAD, `EVIDENCE_FLOOR=live` hides every tool no live run has passed.
- **Eight fixes from the tracker.** Among them: a crashed AutoCAD is reattached (`cad_connection_lost`), and two servers on one AutoCAD know about each other (`CAD_SEAT`).

[1.9 and 1.8 in detail](https://github.com/U-C4N/Autocad-MCP/blob/main/docs/whats-new.md) · [every release](https://github.com/U-C4N/Autocad-MCP/blob/main/CHANGELOG.md)

## Evidence

Every number here comes from a script in [`benchmarks/`](https://github.com/U-C4N/Autocad-MCP/blob/main/benchmarks/README.md) and is published as JSON. 83 deterministic headless checks run against two releases:

| Version | Checks passing | Pass rate | Fixed | Regressed |
|---|---:|---:|---:|---:|
| v1.7.0 *(baseline)* | 61 / 83 | 73.5 % | — | — |
| **v1.8.0** | **83 / 83** | **100 %** | 22 | **0** |

- **Tasks:** the headless engine passes 47 of the 47 tasks it attempts, out of 49 ([report](https://github.com/U-C4N/Autocad-MCP/tree/main/benchmarks/results/published/lanes-v9)).
- **Critique:** it catches 13 of 15 seeded defects, and [`mutation-catch.json`](https://github.com/U-C4N/Autocad-MCP/blob/main/benchmarks/results/published/mutation-catch.json) names the two it misses.
- **Standards:** [the clause matrix](https://github.com/U-C4N/Autocad-MCP/blob/main/docs/standards-clause-coverage.md) says for ISO 5457, 7200, 128, 129, 1101 and ISA-5.1 what is checked, what is only drawn, and what stays with the drafter.

## What this release is bad at

- **Speed.** Creating entities one call at a time headlessly is slower than in 1.4: 1.25× for 2,000 lines when 1.6 was measured, and not won back since. The live speed-ups of 1.8 missed three of their four targets.
- **Four feature tables are empty.** Retaining-ring grooves, undercuts, centre holes and O-ring grooves are refused at every size until their rows are copied from the licensed standards.
- **Takeoff lengths are estimates**, and are labelled so.
- **Raw commands are a guardrail, not a security boundary.** To close them, set `TOOL_DENYLIST=system_run_command,system_run_lisp`.
- **Paths are open until you set `ALLOWED_PATHS`.** Only system folders are refused by default.
- **Untested:** BricsCAD, ZWCAD and GstarCAD. There is no Plant 3D support.

[Every limit, with its measurement](https://github.com/U-C4N/Autocad-MCP/blob/main/docs/limits.md).

## Configuration

Set these in the `env` block of your MCP client. A `.env` file is not read.

| Variable | Default | Purpose |
|---|---|---|
| `AUTOCAD_MCP_BACKEND` | `auto` | `com` for live AutoCAD, `ezdxf` for headless |
| `ALLOWED_PATHS` | *(empty)* | Folders the server may touch, separated by commas |
| `READ_ONLY` | `false` | `true` runs only reading tools and writes no file |
| `TOOL_PACKS` | `all` | Packs to show: `core,pid,settings,mech,arch,plant` |
| `DISCOVERY_MODE` | `search` | `off` lists the whole catalogue instead of six tools |
| `CAD_LAUNCH` | `auto` | `never` works only in an AutoCAD you opened |
| `CAD_SEAT` | `warn` | `guard` refuses to switch documents while another server uses the same AutoCAD |
| `MCP_AUTH_TOKEN` | *(empty)* | Bearer token for HTTP: `autocad-mcp --transport http --port 8000` |

[All 50 variables](https://github.com/U-C4N/Autocad-MCP/blob/main/docs/configuration.md).

## Development

```bash
uv sync --locked --all-extras
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

`uv.lock` pins every dependency, so this is what CI runs. [How the project is tested and released](https://github.com/U-C4N/Autocad-MCP/blob/main/docs/development.md) · [Roadmap](https://github.com/U-C4N/Autocad-MCP/blob/main/docs/roadmap.md) · [Decisions](https://github.com/U-C4N/Autocad-MCP/tree/main/docs/adr)

## Community

Questions, ideas, or a drawing that came out wrong: join the [Discord server](https://discord.gg/5yjk9Bb5N), open an [issue](https://github.com/U-C4N/Autocad-MCP/issues), or write to [@UEdizaslan](https://x.com/UEdizaslan) on X.

[![Star History Chart](https://api.star-history.com/svg?repos=U-C4N/U-Pool,U-C4N/Autocad-MCP&type=Date&legend=top-left)](https://www.star-history.com/#U-C4N/U-Pool&U-C4N/Autocad-MCP&Date&legend=top-left)

## Author

**Umutcan Edizsalan** · Mechanical engineering work at **Anka-Makine** · GitHub [@U-C4N](https://github.com/U-C4N)

Built from production drawing work, then made model-agnostic through MCP.

## License

[MIT](https://github.com/U-C4N/Autocad-MCP/blob/main/LICENSE)

<!-- MCP registry ownership marker; must equal the "name" in server.json. -->
mcp-name: io.github.u-c4n/autocad-mcp
