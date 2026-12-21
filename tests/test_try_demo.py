"""AC12: ``autocad-mcp try flange`` - the guided first drawing.

The demo draws a flange in-process on the headless engine through the
``dimensioned_part_delivery`` recipe and writes the delivery bundle; every demo
requirement passes, one of them the count of four bolt holes; a missing extra
drops its formats and is reported, never a crash; an unknown demo exits 2.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys

import pytest

import cli
from engineering.recipes.demo import DEMOS, run_demo

HAS_MATPLOTLIB = importlib.util.find_spec("matplotlib") is not None


def _check_bundle(result: dict, out_dir) -> None:
    assert result["ok"] is True, result
    assert result["demo"] == "flange"
    assert os.path.samefile(result["out_dir"], out_dir)
    acceptance = result["acceptance"]
    assert acceptance["passed"] == acceptance["total"] >= 2
    for name in ("drawing.dxf", "manifest.json", "acceptance.json"):
        assert name in result["files"], result["files"]
        assert (out_dir / name).is_file()


def test_the_flange_demo_writes_a_bundle_whose_requirements_all_pass(tmp_path):
    out = tmp_path / "out"
    result = run_demo("flange", out)

    _check_bundle(result, out)
    if HAS_MATPLOTLIB:
        assert result["missing_extras"] == []
        for name in ("drawing.pdf", "preview.png"):
            assert name in result["files"] and (out / name).is_file()


def test_one_flange_requirement_counts_the_four_bolt_holes():
    items = {item["id"]: item for item in DEMOS["flange"]["requirements"]["items"]}
    assert items["C1"]["quantity"] == "count"
    assert items["C1"]["target"] == {"exact": 4}
    bolts = next(f for f in DEMOS["flange"]["spec"]["features"] if f["id"] == "bolts")
    assert bolts["count"] == 4 and bolts["kind"] == "hole_circle"


def test_formats_limit_the_bundle(tmp_path):
    out = tmp_path / "out"
    result = run_demo("flange", out, formats=("dxf",))

    _check_bundle(result, out)
    assert not (out / "drawing.pdf").exists()
    assert "drawing.pdf" not in result["files"]
    assert result["missing_extras"] == []


def test_a_missing_matplotlib_drops_pdf_and_png_and_is_reported(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "matplotlib", None)
    out = tmp_path / "out"
    result = run_demo("flange", out)

    _check_bundle(result, out)
    assert not (out / "drawing.pdf").exists()
    assert not (out / "preview.png").exists()
    assert result["missing_extras"] == ["pdf"]


def test_an_unknown_demo_is_refused_with_the_known_names(tmp_path):
    with pytest.raises(ValueError, match="flange"):
        run_demo("teapot", tmp_path / "out")


def test_run_demo_leaves_the_backend_variable_as_it_found_it(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOCAD_MCP_BACKEND", "auto")
    run_demo("flange", tmp_path / "out", formats=("dxf",))
    assert os.environ["AUTOCAD_MCP_BACKEND"] == "auto"


def test_cli_try_flange_prints_json(tmp_path, capsys):
    out = tmp_path / "bundle"
    code = cli.main(["try", "flange", "--out", str(out), "--no-open", "--json"])

    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert (out / "drawing.dxf").is_file()


def test_cli_try_an_unknown_demo_exits_2_naming_the_demos(capsys):
    code = cli.main(["try", "teapot", "--no-open"])

    assert code == 2
    captured = capsys.readouterr()
    assert "flange" in captured.out + captured.err


def test_cli_try_without_a_name_lists_the_demos(capsys):
    code = cli.main(["try"])

    assert code == 0
    assert "flange" in capsys.readouterr().out
