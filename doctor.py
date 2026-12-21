"""``autocad-mcp doctor``: one read-only report of this machine's setup (AC11).

Each check answers one question - is Python new enough, is the package and its
extras installed, which AutoCAD releases are registered, is one running, can
the headless engine read a DWG (accoreconsole, the ODA File Converter), is the
state folder usable and how large is its journal, do several MCP servers share
one AutoCAD seat, does every environment value parse, which MCP client configs
launch this server, is uv there - and returns one row
``{id, status, summary, detail, fix}`` with ``status`` ``ok`` / ``warn`` /
``fail`` / ``skip``.

Rules:

* The doctor writes nothing: it reads files, the registry and the process
  list, prints and exits. Dead seat registrations are counted out, never
  removed (``backends.seat.seat_report`` removes them; the doctor does not
  call it).
* A check that raises is a ``fail`` row naming the exception; ``run_checks``
  itself never raises.
* An MCP client config's ``env`` block is reported by its keys only - never a
  value - because ``system_status(detail="doctor")`` is reachable by a
  read-only token.
* Only the standard library is imported here at import time, so
  ``autocad-mcp doctor`` runs on a broken install and never imports the server.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path

__all__ = ["CHECKS", "JOURNAL_WARN_BYTES", "Row", "main", "redact", "run_checks"]

#: A journal above this many bytes is a ``warn`` (500 MB).
JOURNAL_WARN_BYTES = 500 * 1024 * 1024

#: The oldest Python the package supports (``requires-python``).
MIN_PYTHON = (3, 11)

STATUSES: tuple[str, ...] = ("ok", "warn", "fail", "skip")

#: ``backends/dwg_read.py``'s fixed fallback, repeated here so the doctor does
#: not import the engine (whose import builds ``config.settings``).
ACCORE_DEFAULT_PATH = r"C:\Program Files\Autodesk\AutoCAD 2026\accoreconsole.exe"
_ACCORE_DISABLED = frozenset({"off", "none", "false", "0", "no"})

#: Words that make an MCP client entry ours (command or arguments).
_OURS = ("autocad-mcp", "autocad_mcp")

#: Environment variables the server reads; reported by name when set, never by value.
KNOWN_VARIABLES: tuple[str, ...] = (
    "AUTOCAD_MCP_BACKEND",
    "CAD_PROGID",
    "CAD_LAUNCH",
    "CAD_SEAT",
    "LISP_POLICY",
    "ACADMCP_STATE_DIR",
    "ACCORECONSOLE_PATH",
    "ACCORECONSOLE_TIMEOUT_S",
    "ALLOWED_PATHS",
    "COM_CALL_TIMEOUT",
    "COM_REFRESH_MODE",
    "COM_REFRESH_UPDATE_MAX",
    "COM_SNAPSHOT_TTL",
    "COMMAND_DEADLINE_S",
    "DANGEROUS_COMMANDS_ENABLED",
    "DISCOVERY_MODE",
    "DISCOVERY_PINNED",
    "ENABLE_3D",
    "EZDXF_CALL_TIMEOUT",
    "EZDXF_UNDO_DEPTH",
    "JOURNAL_ARGS",
    "JOURNAL_DURABLE",
    "JOURNAL_RESULT_MAX_KB",
    "JOURNAL_RETAIN_DAYS",
    "JOURNAL_SYNC",
    "LOG_LEVEL",
    "MAX_DXF_BYTES",
    "MAX_HTTP_BODY_BYTES",
    "MAX_LIST_LIMIT",
    "MAX_QA_ENTITIES",
    "MAX_TOOL_COST",
    "MCP_AUTH_TOKEN",
    "MCP_AUTH_TOKEN_READONLY",
    "READ_ONLY",
    "TOOL_ALLOWLIST",
    "TOOL_DENYLIST",
    "TOOL_PACKS",
    "TOOL_PROFILE",
)

#: Closed values ``config.Settings`` does not check itself (the server falls
#: back with a warning at startup).
_CLOSED_VALUES: dict[str, tuple[str, ...]] = {
    "AUTOCAD_MCP_BACKEND": ("auto", "com", "ezdxf"),
    "TOOL_PROFILE": ("full", "lean"),
    "DISCOVERY_MODE": ("search", "off"),
}


@dataclass
class Row:
    """One check's answer."""

    id: str
    status: str
    summary: str
    detail: dict = field(default_factory=dict)
    fix: str = ""

    def to_dict(self) -> dict:
        status = self.status if self.status in STATUSES else "fail"
        return {
            "id": self.id,
            "status": status,
            "summary": str(self.summary),
            "detail": dict(self.detail or {}),
            "fix": str(self.fix or ""),
        }


@dataclass
class Context:
    """What every check reads: the environment judged, the home folder, live."""

    env: Mapping[str, str]
    home: Path
    live: bool
    env_given: bool
    shared: dict = field(default_factory=dict)

    def get(self, name: str, default: str = "") -> str:
        value = self.env.get(name)
        if value is None and sys.platform == "win32":
            upper = name.upper()
            for key, got in self.env.items():
                if key.upper() == upper:
                    value = got
                    break
        return default if value is None else str(value)

    def which(self, command: str) -> str | None:
        """The command's full path under this environment's PATH, or None."""
        if not command:
            return None
        candidate = Path(command).expanduser()
        if candidate.is_absolute() or os.sep in command or (os.altsep and os.altsep in command):
            return str(candidate) if candidate.is_file() else None
        return shutil.which(command, path=self.get("PATH") or None)


# ── checks ────────────────────────────────────────────────────────────────────


def check_python(ctx: Context) -> Row:
    info = sys.version_info
    version = f"{info.major}.{info.minor}.{info.micro}"
    detail = {"version": version, "executable": sys.executable, "platform": sys.platform}
    if (info.major, info.minor) < MIN_PYTHON:
        return Row(
            "python",
            "fail",
            f"Python {version} is older than {MIN_PYTHON[0]}.{MIN_PYTHON[1]}",
            detail,
            f"Install Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]} or newer.",
        )
    return Row("python", "ok", f"Python {version}", detail)


def _has(module: str) -> bool:
    import importlib.util

    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


def check_package(ctx: Context) -> Row:
    from importlib.metadata import PackageNotFoundError
    from importlib.metadata import version as dist_version

    try:
        installed: str | None = dist_version("autocad-mcp-pro")
    except PackageNotFoundError:
        installed = None
    core = {name: _has(name) for name in ("fastmcp", "ezdxf")}
    extras = {
        "com": _has("win32com"),
        "pdf": _has("matplotlib") and _has("PIL"),
        "office": _has("openpyxl"),
    }
    detail = {
        "version": _version(),
        "installed": installed,
        "source": str(Path(__file__).resolve().parent),
        "core": core,
        "extras": extras,
    }
    missing_core = [name for name, ok in core.items() if not ok]
    if missing_core:
        return Row(
            "package",
            "fail",
            f"core dependencies missing: {', '.join(missing_core)}",
            detail,
            "Reinstall: pip install autocad-mcp-pro (or uvx autocad-mcp-pro).",
        )
    absent = [name for name, ok in extras.items() if not ok]
    summary = f"autocad-mcp-pro {_version()}" + (
        f"; extras missing: {', '.join(absent)}" if absent else "; every extra installed"
    )
    if sys.platform == "win32" and not extras["com"]:
        return Row(
            "package",
            "warn",
            summary + " (live AutoCAD needs [com])",
            detail,
            'pip install "autocad-mcp-pro[com]"',
        )
    return Row("package", "ok", summary, detail)


def _installs(ctx: Context) -> list:
    if "installs" not in ctx.shared:
        from backends.cad_install import find_autocad_installs

        ctx.shared["installs"] = find_autocad_installs()
    return ctx.shared["installs"]


def check_autocad_installs(ctx: Context) -> Row:
    if sys.platform != "win32":
        return Row("autocad_installs", "skip", "AutoCAD runs on Windows only; headless here")
    installs = _installs(ctx)
    rows = [
        {
            "release": i.release,
            "name": i.name,
            "location": i.location,
            "accoreconsole": i.accoreconsole,
        }
        for i in installs
    ]
    if not rows:
        return Row(
            "autocad_installs",
            "warn",
            "no AutoCAD is registered: the headless (ezdxf) engine only",
            {"installs": []},
            "Install AutoCAD for the live engine, or set AUTOCAD_MCP_BACKEND=ezdxf.",
        )
    names = ", ".join(r["name"] or r["release"] for r in rows)
    return Row("autocad_installs", "ok", f"{len(rows)} registered: {names}", {"installs": rows})


def _acad_pids() -> list[int]:
    """Running ``acad.exe`` processes (Windows ``tasklist``; read-only)."""
    proc = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq acad.exe", "/FO", "CSV", "/NH"],
        capture_output=True,
        text=True,
        timeout=20,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    pids = []
    for line in (proc.stdout or "").splitlines():
        cells = [c.strip().strip('"') for c in line.split('","')]
        if len(cells) > 1 and cells[0].lower().lstrip('"') == "acad.exe":
            with contextlib.suppress(ValueError):
                pids.append(int(cells[1]))
    return pids


def _get_active_object(progid: str):
    """Attach to a running CAD application (read-only use only)."""
    import pythoncom  # noqa: F401 - pywin32; ImportError means no live check
    import win32com.client

    pythoncom.CoInitialize()
    return win32com.client.GetActiveObject(progid)


def _live_probe(ctx: Context) -> Row:
    progid = ctx.get("CAD_PROGID").strip() or "AutoCAD.Application"
    try:
        app = _get_active_object(progid)
    except ImportError as exc:
        return Row(
            "autocad_running",
            "skip",
            f"pywin32 is not installed: no live check ({exc})",
            {"progid": progid},
            'pip install "autocad-mcp-pro[com]"',
        )
    except Exception as exc:  # noqa: BLE001 - not running, or refused
        return Row(
            "autocad_running",
            "warn",
            f"GetActiveObject({progid!r}) found no running application: {exc}",
            {"progid": progid},
            "Start AutoCAD, or leave CAD_LAUNCH=auto so the first call starts it.",
        )
    live: dict = {"version": None, "quiescent": None, "documents": None}
    with contextlib.suppress(Exception):
        live["version"] = str(app.Version)
    with contextlib.suppress(Exception):
        live["quiescent"] = bool(app.GetAcadState().IsQuiescent)
    with contextlib.suppress(Exception):
        live["documents"] = int(app.Documents.Count)
    detail = {"progid": progid, "live": live}
    if live["quiescent"] is False:
        return Row(
            "autocad_running",
            "warn",
            f"AutoCAD {live['version']} is busy (a command or a dialog is open)",
            detail,
            "Press ESC in AutoCAD and close any open dialog.",
        )
    return Row(
        "autocad_running",
        "ok",
        f"AutoCAD {live['version']} answers: {live['documents']} document(s), idle",
        detail,
    )


def check_autocad_running(ctx: Context) -> Row:
    if ctx.live:
        row = _live_probe(ctx)
        if sys.platform == "win32":
            with contextlib.suppress(Exception):
                row.detail["pids"] = _acad_pids()
        return row
    if sys.platform != "win32":
        return Row("autocad_running", "skip", "AutoCAD runs on Windows only")
    pids = _acad_pids()
    ctx.shared["acad_pids"] = pids
    if pids:
        return Row(
            "autocad_running",
            "ok",
            f"acad.exe running (pid {', '.join(map(str, pids))}); --live attaches read-only",
            {"pids": pids},
        )
    if ctx.get("CAD_LAUNCH").strip().lower() == "never":
        return Row(
            "autocad_running",
            "warn",
            "AutoCAD is not running and CAD_LAUNCH=never will not start it",
            {"pids": []},
            "Start AutoCAD before the first live call, or unset CAD_LAUNCH.",
        )
    return Row(
        "autocad_running",
        "ok",
        "AutoCAD is not running (CAD_LAUNCH=auto starts it on the first live call)",
        {"pids": []},
    )


def check_accoreconsole(ctx: Context) -> Row:
    raw = ctx.get("ACCORECONSOLE_PATH").strip()
    if raw.lower() in _ACCORE_DISABLED:
        return Row("accoreconsole", "skip", "disabled by ACCORECONSOLE_PATH=" + raw)
    if raw:
        if Path(raw).is_file():
            return Row("accoreconsole", "ok", f"ACCORECONSOLE_PATH={raw}", {"path": raw})
        return Row(
            "accoreconsole",
            "fail",
            f"ACCORECONSOLE_PATH={raw} is not a file",
            {"path": raw},
            "Point ACCORECONSOLE_PATH at accoreconsole.exe in the AutoCAD folder, or unset it.",
        )
    if sys.platform != "win32":
        return Row("accoreconsole", "skip", "accoreconsole runs on Windows only")
    for install in _installs(ctx):
        if install.accoreconsole and Path(install.accoreconsole).is_file():
            return Row(
                "accoreconsole",
                "ok",
                f"found in {install.name or install.release}",
                {"path": install.accoreconsole},
            )
    if Path(ACCORE_DEFAULT_PATH).is_file():
        return Row(
            "accoreconsole", "ok", "found at the default path", {"path": ACCORE_DEFAULT_PATH}
        )
    return Row(
        "accoreconsole",
        "warn",
        "no accoreconsole.exe found: headless DWG reading needs it or the ODA converter",
        {"path": None},
        "Set ACCORECONSOLE_PATH to accoreconsole.exe, or install the ODA File Converter.",
    )


def check_oda_converter(ctx: Context) -> Row:
    from ezdxf.addons import odafc

    if odafc.is_installed():
        return Row("oda_converter", "ok", "ODA File Converter installed (headless DWG read/write)")
    return Row(
        "oda_converter",
        "warn",
        "ODA File Converter not found: drawing_export_dwg is refused headlessly",
        {},
        "Install it from https://www.opendesign.com/guestfiles/oda_file_converter",
    )


def _state_folder(ctx: Context) -> Path:
    raw = ctx.get("ACADMCP_STATE_DIR").strip()
    if raw:
        return Path(raw).expanduser()
    from backends.journal_store import default_state_dir

    return default_state_dir(_EnvView(ctx))


class _EnvView(Mapping):
    """``ctx.env`` as a Mapping with Windows' case-insensitive lookup."""

    def __init__(self, ctx: Context):
        self._ctx = ctx

    def __getitem__(self, key: str) -> str:
        value = self._ctx.get(key, None)  # type: ignore[arg-type]
        if value is None:
            raise KeyError(key)
        return value

    def get(self, key, default=None):
        value = self._ctx.get(key, None)  # type: ignore[arg-type]
        return default if value is None else value

    def __iter__(self) -> Iterator[str]:
        return iter(self._ctx.env)

    def __len__(self) -> int:
        return len(self._ctx.env)


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def check_state_dir(ctx: Context) -> Row:
    from backends.journal_store import JOURNAL_FILE, StateDirRefusedError
    from backends.journal_store import check_state_dir as refuse

    folder = _state_folder(ctx)
    detail: dict = {"path": str(folder)}
    durable = ctx.get("JOURNAL_DURABLE").strip().lower()
    if durable in ("off", "false", "0", "no"):
        detail["durable"] = False
    try:
        folder = refuse(folder)
    except StateDirRefusedError as exc:
        return Row(
            "state_dir",
            "warn",
            f"refused: {exc}",
            detail,
            "Point ACADMCP_STATE_DIR at a private folder outside any checkout and drawings.",
        )
    detail["path"] = str(folder)
    ctx.shared["state_dir"] = folder
    if not folder.is_dir():
        detail.update(exists=False, journal_bytes=0)
        return Row("state_dir", "ok", f"{folder} (not created yet)", detail)
    journal = folder / JOURNAL_FILE
    journal_bytes = sum(
        _size(journal.with_name(journal.name + suffix)) for suffix in ("", "-wal", "-shm")
    )
    detail.update(exists=True, journal_bytes=journal_bytes)
    megabytes = journal_bytes / (1024 * 1024)
    if journal_bytes > JOURNAL_WARN_BYTES:
        return Row(
            "state_dir",
            "warn",
            f"journal is {megabytes:.1f} MB (warns above {JOURNAL_WARN_BYTES // (1024 * 1024)} MB)",
            detail,
            "Lower JOURNAL_RETAIN_DAYS, or delete journal.sqlite3 while no server runs.",
        )
    return Row("state_dir", "ok", f"{folder}; journal {megabytes:.1f} MB", detail)


def _seat_rows(folder: Path) -> list[tuple[int, str | None]]:
    rows = []
    for path in sorted(folder.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            rows.append((int(data["pid"]), data.get("token") or None))
        except (OSError, ValueError, KeyError, TypeError):
            with contextlib.suppress(ValueError):
                rows.append((int(path.stem), None))
    return rows


def check_seat(ctx: Context) -> Row:
    from backends.journal_store import owner_alive

    state = ctx.shared.get("state_dir")
    if state is None:
        try:
            from backends.journal_store import check_state_dir as refuse

            state = refuse(_state_folder(ctx))
        except Exception as exc:  # noqa: BLE001 - no registry without a state folder
            return Row("seat", "skip", f"no seat registry: {exc}")
    root = Path(state) / "seats"
    seats: dict[str, list[int]] = {}
    if root.is_dir():
        for folder in sorted(p for p in root.iterdir() if p.is_dir()):
            alive = sorted({pid for pid, token in _seat_rows(folder) if owner_alive(pid, token)})
            if alive:
                seats[folder.name] = alive
    detail = {"seats": [{"acad_pid": k, "servers": len(v), "pids": v} for k, v in seats.items()]}
    shared = {k: v for k, v in seats.items() if len(v) > 1}
    if shared:
        names = "; ".join(f"AutoCAD pid {k}: {len(v)} servers" for k, v in shared.items())
        mode = ctx.get("CAD_SEAT").strip().lower() or "warn"
        return Row(
            "seat",
            "warn",
            f"one AutoCAD is shared ({names}); CAD_SEAT={mode}",
            detail,
            "Close the extra MCP clients, or set CAD_SEAT=guard to refuse document switches.",
        )
    if not seats:
        return Row("seat", "ok", "no live MCP server is attached to an AutoCAD", detail)
    return Row("seat", "ok", f"{len(seats)} AutoCAD seat(s), one server each", detail)


@contextlib.contextmanager
def _patched_environ(env: Mapping[str, str] | None) -> Iterator[None]:
    if env is None:
        yield
        return
    saved = dict(os.environ)
    try:
        os.environ.clear()
        os.environ.update({str(k): str(v) for k, v in env.items()})
        yield
    finally:
        os.environ.clear()
        os.environ.update(saved)


class _Collect(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self.thread = threading.get_ident()
        self.records: list[logging.LogRecord] = []
        self._seen: set[int] = set()

    def emit(self, record: logging.LogRecord) -> None:
        if record.thread != self.thread or id(record) in self._seen:
            return
        self._seen.add(id(record))
        self.records.append(record)


def check_env(ctx: Context) -> Row:
    collect = _Collect()
    loggers = [logging.getLogger(), logging.getLogger("autocad_mcp")]
    for logger in loggers:
        logger.addHandler(collect)
    error: BaseException | None = None
    problems: list[str] = []
    try:
        with _patched_environ(ctx.env if ctx.env_given else None):
            try:
                import config

                config.Settings()
            except Exception as exc:  # noqa: BLE001 - the variable that broke it
                error = exc
            for name, choices in _CLOSED_VALUES.items():
                raw = ctx.get(name).strip().lower()
                if raw and raw not in choices:
                    problems.append(
                        f"{name}={raw!r} is not one of {', '.join(choices)} "
                        "(the server falls back with a warning)"
                    )
            try:
                from backends.journal_store import JournalSettings

                JournalSettings.from_env(_EnvView(ctx))
            except ValueError as exc:
                problems.append(f"{exc} (the journal is kept in memory only)")
    finally:
        for logger in loggers:
            logger.removeHandler(collect)
    warnings = [record.getMessage() for record in collect.records] + problems
    set_names = sorted(name for name in KNOWN_VARIABLES if ctx.get(name).strip())
    detail: dict = {"set": set_names, "warnings": warnings}
    if error is not None:
        detail["error"] = f"{type(error).__name__}: {error}"
        return Row(
            "env",
            "fail",
            f"the server would not start: {error}",
            detail,
            "Correct or unset the variable named above.",
        )
    if warnings:
        return Row(
            "env",
            "warn",
            "; ".join(warnings),
            detail,
            "Correct or unset the variables named above.",
        )
    shown = ", ".join(set_names) if set_names else "none set; defaults apply"
    return Row("env", "ok", f"every value parses ({shown})", detail)


# ── MCP client configs ────────────────────────────────────────────────────────


def _client_files(ctx: Context) -> list[tuple[str, Path]]:
    home = ctx.home
    if sys.platform == "win32":
        appdata = ctx.get("APPDATA").strip()
        desktop_root = Path(appdata) if appdata else home / "AppData" / "Roaming"
    elif sys.platform == "darwin":
        desktop_root = home / "Library" / "Application Support"
    else:
        desktop_root = Path(ctx.get("XDG_CONFIG_HOME").strip() or home / ".config")
    return [
        ("claude_desktop", desktop_root / "Claude" / "claude_desktop_config.json"),
        ("claude_code", home / ".claude.json"),
        ("cursor", home / ".cursor" / "mcp.json"),
        ("codex", home / ".codex" / "config.toml"),
        ("opencode", home / ".config" / "opencode" / "opencode.json"),
    ]


def _servers_of(client: str, data: dict) -> list[tuple[str, dict, str | None]]:
    """``(name, entry, scope)`` for every server entry a client config holds."""
    out: list[tuple[str, dict, str | None]] = []

    def take(table, scope=None):
        if isinstance(table, dict):
            for name, entry in table.items():
                if isinstance(entry, dict):
                    out.append((str(name), entry, scope))

    if client == "codex":
        take(data.get("mcp_servers"))
    elif client == "opencode":
        take(data.get("mcp"))
    else:
        take(data.get("mcpServers"))
        if client == "claude_code" and isinstance(data.get("projects"), dict):
            for project, settings in data["projects"].items():
                if isinstance(settings, dict):
                    take(settings.get("mcpServers"), str(project))
    return out


def _normalise(client: str, entry: dict) -> tuple[str, list[str], list[str]]:
    """``(command, args, env keys)``; OpenCode spells the command as one list."""
    command = entry.get("command")
    args = entry.get("args") or []
    if isinstance(command, list):
        parts = [str(part) for part in command]
        command, args = (parts[0] if parts else ""), parts[1:] + [str(a) for a in args]
    env = entry.get("environment" if client == "opencode" else "env")
    if not isinstance(env, dict):
        env = entry.get("env") if isinstance(entry.get("env"), dict) else {}
    if not isinstance(args, list):
        args = [str(args)]
    return str(command or ""), [str(a) for a in args], sorted(str(k) for k in env)


def check_clients(ctx: Context) -> Row:
    import tomllib

    entries: list[dict] = []
    errors: list[dict] = []
    for client, path in _client_files(ctx):
        if not path.is_file():
            continue
        try:
            raw = path.read_text(encoding="utf-8")
            data = tomllib.loads(raw) if path.suffix == ".toml" else json.loads(raw)
        except (OSError, ValueError) as exc:
            errors.append({"client": client, "path": str(path), "error": str(exc)})
            continue
        if not isinstance(data, dict):
            continue
        for name, entry, scope in _servers_of(client, data):
            command, args, env_keys = _normalise(client, entry)
            text = " ".join([command, *args]).lower()
            if not any(word in text for word in _OURS):
                continue
            row = {
                "client": client,
                "name": name,
                "path": str(path),
                "command": command,
                "args": args,
                "env_keys": env_keys,
                "found": ctx.which(command) is not None,
            }
            if scope is not None:
                row["project"] = scope
            if entry.get("enabled") is False or entry.get("disabled") is True:
                row["enabled"] = False
            entries.append(row)
    detail = {"entries": entries, "errors": errors}
    missing = [e for e in entries if not e["found"]]
    if missing:
        names = ", ".join(f"{e['client']}:{e['name']} ({e['command']})" for e in missing)
        return Row(
            "clients",
            "fail",
            f"command not found for {names}",
            detail,
            "Install the command (uv: https://docs.astral.sh/uv/) or use its full path.",
        )
    if len(entries) > 1:
        names = ", ".join(f"{e['client']}:{e['name']}" for e in entries)
        return Row(
            "clients",
            "warn",
            f"{len(entries)} client entries launch this server ({names}); "
            f"{len(entries)} servers could share one AutoCAD seat",
            detail,
            "Keep one entry per client you use at a time, or set CAD_SEAT=guard.",
        )
    if errors:
        return Row(
            "clients",
            "warn",
            "unreadable config: " + ", ".join(f"{e['client']} ({e['error']})" for e in errors),
            detail,
            "Fix the JSON / TOML syntax of the file named above.",
        )
    if entries:
        e = entries[0]
        return Row("clients", "ok", f"{e['client']}:{e['name']} launches this server", detail)
    return Row(
        "clients",
        "skip",
        "no Claude Desktop, Claude Code, Cursor, Codex or OpenCode entry launches this server",
        detail,
        'Add {"command": "uvx", "args": ["autocad-mcp-pro"]} to your client\'s MCP servers.',
    )


def check_uv(ctx: Context) -> Row:
    found = {name: ctx.which(name) for name in ("uv", "uvx")}
    detail: dict = dict(found)
    if not found["uv"] and not found["uvx"]:
        return Row(
            "uv",
            "warn",
            "uv / uvx not found on PATH (needed only for uvx installs)",
            detail,
            "Install uv: https://docs.astral.sh/uv/getting-started/installation/",
        )
    exe = found["uv"] or found["uvx"]
    with contextlib.suppress(Exception):
        proc = subprocess.run(
            [exe, "--version"],
            capture_output=True,
            text=True,
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        detail["version"] = (proc.stdout or "").strip() or None
    if not found["uvx"]:
        return Row("uv", "warn", "uv found but uvx is not", detail, "Reinstall uv.")
    return Row("uv", "ok", detail.get("version") or "uv and uvx found", detail)


CHECKS: dict[str, Callable[[Context], Row]] = {
    "python": check_python,
    "package": check_package,
    "autocad_installs": check_autocad_installs,
    "autocad_running": check_autocad_running,
    "accoreconsole": check_accoreconsole,
    "oda_converter": check_oda_converter,
    "state_dir": check_state_dir,
    "seat": check_seat,
    "env": check_env,
    "clients": check_clients,
    "uv": check_uv,
}


def _version() -> str:
    try:
        from version import __version__

        return str(__version__)
    except Exception:  # noqa: BLE001 - a broken install still gets its report
        return "unknown"


def _run_one(check_id: str, check: Callable[[Context], Row], ctx: Context) -> dict:
    try:
        row = check(ctx)
        if not isinstance(row, Row):
            raise TypeError(f"check returned {type(row).__name__}, not Row")
        row.id = check_id
    except BaseException as exc:  # noqa: BLE001 - one check never stops the report
        if isinstance(exc, KeyboardInterrupt):
            raise
        row = Row(
            check_id,
            "fail",
            f"the check raised {type(exc).__name__}: {exc}",
            {"exception": type(exc).__name__},
            "Report this output at https://github.com/U-C4N/Autocad-MCP/issues",
        )
    return row.to_dict()


def run_checks(
    *,
    live: bool = False,
    env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> dict:
    """Every check's row, in order: ``{ok, version, live, checks}``.

    ``env`` is the environment judged (default ``os.environ``); ``home`` the
    folder the client configs are read under (default ``Path.home()``).
    ``live`` attaches to a running AutoCAD with ``GetActiveObject``, read-only.
    Never raises; ``ok`` is false when any row is ``fail``.
    """
    ctx = Context(
        env=os.environ if env is None else dict(env),
        home=Path(home) if home is not None else Path.home(),
        live=bool(live),
        env_given=env is not None,
    )
    checks = [_run_one(check_id, check, ctx) for check_id, check in CHECKS.items()]
    return {
        "ok": not any(row["status"] == "fail" for row in checks),
        "version": _version(),
        "live": bool(live),
        "checks": checks,
    }


# ── redaction and printing ────────────────────────────────────────────────────


def redact(report, *, home: Path | None = None, user: str | None = None):
    """The report with the home folder as ``~`` and the user name as ``<user>``."""
    home = Path.home() if home is None else Path(home)
    if user is None:
        user = os.environ.get("USERNAME") or os.environ.get("USER") or ""
    flags = re.IGNORECASE if sys.platform == "win32" else 0
    spellings = sorted({str(home), str(home).replace("\\", "/")}, key=len, reverse=True)
    home_re = re.compile("|".join(re.escape(s) for s in spellings if len(s) > 1), flags)
    user_re = re.compile(re.escape(user), re.IGNORECASE) if len(user) >= 2 else None

    def walk(value):
        if isinstance(value, str):
            value = home_re.sub("~", value) if home_re.pattern else value
            return user_re.sub("<user>", value) if user_re is not None else value
        if isinstance(value, dict):
            return {walk(k): walk(v) for k, v in value.items()}
        if isinstance(value, list | tuple):
            return [walk(v) for v in value]
        return value

    return walk(report)


def format_text(report: dict) -> str:
    lines = [
        f"autocad-mcp doctor {report.get('version')}" + (" (live)" if report.get("live") else "")
    ]
    width = max((len(row["id"]) for row in report["checks"]), default=8)
    counts = dict.fromkeys(STATUSES, 0)
    for row in report["checks"]:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
        lines.append(f"  {row['status']:<5} {row['id']:<{width}}  {row['summary']}")
        if row["fix"] and row["status"] in ("warn", "fail"):
            lines.append(f"  {'':<5} {'':<{width}}  fix: {row['fix']}")
    lines.append(", ".join(f"{counts[s]} {s}" for s in STATUSES))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """``autocad-mcp doctor [--json] [--redact] [--live]``; 1 when a check fails."""
    parser = argparse.ArgumentParser(
        prog="autocad-mcp doctor",
        description="Check this machine's AutoCAD MCP Pro setup. Reads only; writes nothing.",
    )
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    parser.add_argument(
        "--redact",
        action="store_true",
        help="replace the home folder with ~ and the user name with <user>",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="also attach to a running AutoCAD (GetActiveObject, read-only)",
    )
    args = parser.parse_args(argv)
    report = run_checks(live=args.live)
    shown = redact(report) if args.redact else report
    _emit(json.dumps(shown, indent=2) if args.json else format_text(shown))
    return 1 if not report["ok"] else 0


def _emit(text: str) -> None:
    """Print, replacing what the console's code page cannot show."""
    try:
        print(text)
    except UnicodeEncodeError:
        encoding = getattr(sys.stdout, "encoding", None) or "ascii"
        print(text.encode(encoding, errors="replace").decode(encoding))


if __name__ == "__main__":
    sys.exit(main())
