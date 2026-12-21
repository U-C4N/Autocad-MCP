"""The console entry points: ``cli:main`` for both scripts, ``server.main`` behind it.

Every test takes ``server`` from ``sys.modules`` at the moment it runs
(``importlib.import_module``), never from a top-level import: another test file
(tests/test_http_auth.py) pops ``server`` and imports it again, and ``cli.main``
starts whatever ``sys.modules["server"]`` holds then. Patching ``mcp.run`` on a
stale module would let the real stdio server start.
"""

from __future__ import annotations

import importlib
import sys
import tomllib
from pathlib import Path
from unittest.mock import MagicMock

import cli


def _server():
    return importlib.import_module("server")


def test_packaged_console_script_targets_callable_main():
    metadata = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))

    scripts = metadata["project"]["scripts"]
    assert scripts["autocad-mcp"] == "cli:main"
    assert scripts["autocad-mcp-pro"] == "cli:main"
    assert callable(cli.main)
    assert callable(_server().main)


def test_cli_without_a_subcommand_runs_server_main(monkeypatch):
    server = _server()
    run = MagicMock()
    monkeypatch.setattr(server.mcp, "run", run)
    monkeypatch.setattr(sys, "argv", ["autocad-mcp"])

    cli.main()

    run.assert_called_once_with()


def test_main_starts_stdio_transport(monkeypatch):
    server = _server()
    run = MagicMock()
    monkeypatch.setattr(server.mcp, "run", run)
    monkeypatch.setattr(sys, "argv", ["autocad-mcp"])

    server.main()

    run.assert_called_once_with()


def test_main_help_exits_without_starting_server(monkeypatch, capsys):
    server = _server()
    run = MagicMock()
    monkeypatch.setattr(server.mcp, "run", run)
    monkeypatch.setattr(sys, "argv", ["autocad-mcp", "--help"])

    try:
        server.main()
    except SystemExit as exc:
        assert exc.code == 0
    else:
        raise AssertionError("--help must exit without starting the server")

    assert "usage:" in capsys.readouterr().out.lower()
    run.assert_not_called()
