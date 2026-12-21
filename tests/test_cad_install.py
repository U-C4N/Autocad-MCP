"""#36: AutoCAD installs are found from the registry, on any drive."""

from __future__ import annotations

import sys
from pathlib import Path

from backends import cad_install, dwg_read
from backends.cad_install import CadInstall, find_autocad_installs


def _rows(tmp_path: Path):
    c = tmp_path / "C" / "AutoCAD 2024"
    d = tmp_path / "D" / "AutoCAD 2026"
    c.mkdir(parents=True)
    d.mkdir(parents=True)
    (d / "accoreconsole.exe").write_bytes(b"MZ")
    rows = [
        ("R24.3", "ACAD-7101:409", {"AcadLocation": str(c), "ProductName": "AutoCAD 2024"}),
        ("R25.1", "ACAD-9101:409", {"AcadLocation": str(d), "ProductName": "AutoCAD 2026"}),
        ("R25.0", "ACAD-8101:409", {"ProductName": "AutoCAD 2025 (no location)"}),
    ]
    return rows, c, d


def test_installs_are_read_newest_first(tmp_path):
    rows, c, d = _rows(tmp_path)
    installs = find_autocad_installs(reader=lambda: iter(rows))
    assert [i.release for i in installs] == ["R25.1", "R24.3"], (
        "a row without AcadLocation is skipped"
    )
    first, second = installs
    assert isinstance(first, CadInstall)
    assert first.product_key == "ACAD-9101:409" and first.name == "AutoCAD 2026"
    assert Path(first.location) == d
    assert first.accoreconsole == str(d / "accoreconsole.exe")
    assert second.accoreconsole is None and Path(second.location) == c


def test_releases_sort_numerically():
    rows = [
        (rel, "ACAD-1:409", {"AcadLocation": f"/nowhere/{rel}", "ProductName": rel})
        for rel in ("R9.0", "R24.3", "R25.0", "R25.1", "R25.10")
    ]
    got = [i.release for i in find_autocad_installs(reader=lambda: rows)]
    assert got == ["R25.10", "R25.1", "R25.0", "R24.3", "R9.0"]


def test_off_windows_there_are_no_installs(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    assert find_autocad_installs() == []


def test_unset_path_uses_the_newest_install_holding_the_console(tmp_path, monkeypatch):
    rows, _c, d = _rows(tmp_path)
    fake = find_autocad_installs(reader=lambda: rows)
    monkeypatch.delenv("ACCORECONSOLE_PATH", raising=False)
    monkeypatch.setattr(cad_install, "find_autocad_installs", lambda reader=None: fake)
    exe, why = dwg_read.accoreconsole_exe()
    assert exe == str(d / "accoreconsole.exe") and why == ""


def test_the_absent_refusal_names_every_searched_folder(tmp_path, monkeypatch):
    rows, c, d = _rows(tmp_path)
    (d / "accoreconsole.exe").unlink()
    fake = find_autocad_installs(reader=lambda: rows)
    monkeypatch.delenv("ACCORECONSOLE_PATH", raising=False)
    monkeypatch.setattr(cad_install, "find_autocad_installs", lambda reader=None: fake)
    monkeypatch.setattr(
        dwg_read, "ACCORE_DEFAULT_PATH", str(tmp_path / "nope" / "accoreconsole.exe")
    )
    exe, why = dwg_read.accoreconsole_exe()
    assert exe is None
    assert str(c) in why and str(d) in why
    assert str(tmp_path / "nope") in why
    assert "ACCORECONSOLE_PATH" in why


def test_off_still_disables(tmp_path, monkeypatch):
    rows, _c, _d = _rows(tmp_path)
    fake = find_autocad_installs(reader=lambda: rows)
    monkeypatch.setattr(cad_install, "find_autocad_installs", lambda reader=None: fake)
    monkeypatch.setenv("ACCORECONSOLE_PATH", "off")
    assert dwg_read.accoreconsole_exe() == (None, "disabled by ACCORECONSOLE_PATH=off")
