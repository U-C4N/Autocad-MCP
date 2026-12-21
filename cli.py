"""The ``autocad-mcp`` / ``autocad-mcp-pro`` console entry point.

``autocad-mcp doctor [--json] [--redact] [--live]`` checks this machine's
setup without starting the server; ``autocad-mcp try [demo] [--out DIR]
[--no-open] [--json]`` is the guided first drawing (a demo part drawn and
delivered in-process on the headless engine; no name lists the demos);
anything else starts the MCP server exactly as ``server.main`` always did (it
reads ``sys.argv`` itself: ``--transport``, ``--host``, ``--port``). ``doctor``
never imports the server, so it runs on an install whose server cannot import.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
import tempfile
from pathlib import Path

__all__ = ["main", "try_main"]


def main(argv: list[str] | None = None):
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] == "doctor":
        import doctor

        return doctor.main(args[1:])
    if args and args[0] == "try":
        return try_main(args[1:])
    import server

    return server.main()


def _emit(text: str, *, err: bool = False) -> None:
    """Print, replacing what the console's code page cannot show (a path's letters)."""
    stream = sys.stderr if err else sys.stdout
    try:
        print(text, file=stream)
    except UnicodeEncodeError:
        encoding = getattr(stream, "encoding", None) or "ascii"
        print(text.encode(encoding, errors="replace").decode(encoding), file=stream)


def _open(path: Path) -> None:
    """Show ``path`` with the platform's own opener; a failure is only a note."""
    try:
        if sys.platform == "win32":
            os.startfile(str(path))  # noqa: S606 - the user asked to see their file
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])  # noqa: S603, S607
        else:
            subprocess.Popen(["xdg-open", str(path)])  # noqa: S603, S607
    except OSError as exc:
        _emit(f"could not open {path}: {exc}", err=True)


def try_main(argv: list[str]) -> int:
    """``autocad-mcp try [demo] [--out DIR] [--no-open] [--json]``."""
    from engineering.recipes.demo import DEMOS, run_demo

    parser = argparse.ArgumentParser(
        prog="autocad-mcp try",
        description="Draw a demo part on the headless engine and deliver it, no AutoCAD needed.",
    )
    parser.add_argument("demo", nargs="?", help=f"one of: {', '.join(DEMOS)}")
    parser.add_argument("--out", help="the bundle folder (default: a new temporary folder)")
    parser.add_argument("--no-open", action="store_true", help="do not open the result")
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    try:
        ns = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0)
    if ns.demo is None:
        lines = ["Demos (autocad-mcp try <demo>):"]
        lines += [f"  {name:<10} {demo['title']}" for name, demo in DEMOS.items()]
        _emit("\n".join(lines))
        return 0
    if ns.demo not in DEMOS:
        _emit(f"unknown demo {ns.demo!r}; demos: {', '.join(DEMOS)}", err=True)
        return 2
    out = Path(ns.out) if ns.out else Path(tempfile.mkdtemp(prefix="acadmcp-try-"))
    # The in-process server logs every call; the demo's answer is the summary below.
    logging.disable(logging.WARNING)
    try:
        result = run_demo(ns.demo, out)
    finally:
        logging.disable(logging.NOTSET)
    if ns.json:
        _emit(json.dumps(result, indent=2))
    else:
        acceptance = result["acceptance"]
        lines = [
            f"{'ok' if result['ok'] else 'FAILED'}: {ns.demo} -> {result['out_dir']}",
            f"  requirements passed: {acceptance['passed']} / {acceptance['total']}",
            f"  files: {', '.join(result['files'])}",
        ]
        if result["missing_extras"]:
            extras = ",".join(result["missing_extras"])
            lines.append(f"  skipped formats: install autocad-mcp-pro[{extras}] to add them")
        for row in result.get("failed", []):
            lines.append(f"  not held: {row.get('id')}: {row.get('error') or row.get('says')}")
        _emit("\n".join(lines))
    if not ns.no_open:
        pdf = Path(result["out_dir"]) / "drawing.pdf"
        _open(pdf if pdf.is_file() else Path(result["out_dir"]))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
