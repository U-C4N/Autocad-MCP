"""Where AutoCAD is installed (#36): read from the registry, on any drive.

Every AutoCAD release registers itself under
``HKLM\\SOFTWARE\\Autodesk\\AutoCAD\\R<major>.<minor>\\ACAD-<product>:<lang>``
with its install folder in ``AcadLocation`` and its name in ``ProductName``.
:func:`find_autocad_installs` reads those keys - so an AutoCAD installed on
``D:\\`` is found as well as one under ``C:\\Program Files`` - and returns them
newest release first. Off Windows there is no registry and no install: ``[]``.

The registry walk is injectable (``reader``) so the ordering and filtering are
testable on any machine.
"""

from __future__ import annotations

import logging
import re
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

__all__ = ["CONSOLE_NAME", "REGISTRY_ROOT", "CadInstall", "find_autocad_installs", "registry_rows"]

#: The key every AutoCAD release registers under (HKEY_LOCAL_MACHINE).
REGISTRY_ROOT = r"SOFTWARE\Autodesk\AutoCAD"

#: AutoCAD's console engine, in the install folder.
CONSOLE_NAME = "accoreconsole.exe"

Row = tuple[str, str, dict]


@dataclass(frozen=True)
class CadInstall:
    """One registered AutoCAD product."""

    release: str  # "R25.1"
    product_key: str  # "ACAD-9101:409"
    name: str  # ProductName, "" when absent
    location: str  # AcadLocation
    accoreconsole: str | None  # the console's path when the folder holds it


def _release_key(release: str) -> tuple[int, ...]:
    """``"R25.1"`` -> ``(25, 1)``; numeric, so R25.10 > R25.1 > R24.3."""
    return tuple(int(n) for n in re.findall(r"\d+", release)) or (-1,)


def registry_rows() -> Iterable[Row]:
    """Yield ``(release, product_key, values)`` for every ``R*\\ACAD-*`` key."""
    import winreg  # Windows only; imported here so the module loads anywhere

    def subkeys(key) -> list[str]:
        names, i = [], 0
        while True:
            try:
                names.append(winreg.EnumKey(key, i))
            except OSError:
                return names
            i += 1

    def value(key, name: str):
        try:
            return winreg.QueryValueEx(key, name)[0]
        except OSError:
            return None

    access = winreg.KEY_READ | getattr(winreg, "KEY_WOW64_64KEY", 0)
    try:
        root = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, REGISTRY_ROOT, 0, access)
    except OSError:
        return
    with root:
        for release in subkeys(root):
            if not release.upper().startswith("R"):
                continue
            try:
                rel_key = winreg.OpenKey(root, release, 0, access)
            except OSError:
                continue
            with rel_key:
                for product in subkeys(rel_key):
                    if not product.upper().startswith("ACAD-"):
                        continue
                    try:
                        prod_key = winreg.OpenKey(rel_key, product, 0, access)
                    except OSError:
                        continue
                    with prod_key:
                        values = {}
                        for name in ("AcadLocation", "ProductName"):
                            got = value(prod_key, name)
                            if got is not None:
                                values[name] = got
                    yield release, product, values


def find_autocad_installs(reader: Callable[[], Iterable[Row]] | None = None) -> list[CadInstall]:
    """Every registered AutoCAD, newest release first; ``[]`` off Windows.

    A product key without ``AcadLocation`` is skipped. ``accoreconsole`` is the
    console's path when the install folder holds ``accoreconsole.exe``.
    """
    if reader is None:
        if sys.platform != "win32":
            return []
        reader = registry_rows
    installs: list[CadInstall] = []
    try:
        rows = list(reader())
    except OSError as exc:  # an unreadable registry is no install, never a crash
        log.debug("AutoCAD registry read failed: %s", exc)
        return []
    for release, product_key, values in rows:
        location = str((values or {}).get("AcadLocation") or "").strip()
        if not location:
            continue
        console = Path(location) / CONSOLE_NAME
        try:
            has_console = console.is_file()
        except OSError:
            has_console = False
        installs.append(
            CadInstall(
                release=str(release),
                product_key=str(product_key),
                name=str((values or {}).get("ProductName") or ""),
                location=location,
                accoreconsole=str(console) if has_console else None,
            )
        )
    installs.sort(key=lambda i: (_release_key(i.release), i.product_key), reverse=True)
    return installs
