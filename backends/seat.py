"""The seat registry (#28): which MCP servers share one running AutoCAD.

Two clients (Claude Desktop and Claude Code, say) each start their own server,
and both attach to the same AutoCAD with ``GetActiveObject``. Each binds a
document of its own; when one switches documents the other's next call is
refused ``active_document_changed`` - an outcome neither can explain without
knowing the other exists.

Every live server that attaches writes one file,
``<ACADMCP_STATE_DIR>/seats/<acad_pid>/<pid>.json``, holding its pid and its
process start token. ``seat_report`` counts only registrations whose owner
still runs - the journal's ``owner_alive`` rule: a pid that is gone, or one
whose start time differs (reused), is dead - and deletes the dead ones. The
folder is ``backends.atomic_write.state_dir()``; when that is refused there is
no registry: ``register_server`` returns None and ``seat_report`` reports this
process alone. Nothing here ever fails a call: the registry is evidence.
"""

from __future__ import annotations

import atexit
import json
import logging
import os
import time
from pathlib import Path

log = logging.getLogger("autocad_mcp.seat")

__all__ = ["register_server", "seat_report", "seats_root", "unregister_server"]

_SEATS = "seats"


def seats_root(state_dir: Path | None = None) -> Path | None:
    """``<state>/seats``, or None when no state folder is usable."""
    if state_dir is None:
        from backends import atomic_write

        state_dir = atomic_write.state_dir()
        if state_dir is None:
            return None
    return Path(state_dir) / _SEATS


def _alone(acad_pid: int) -> dict:
    return {"acad_pid": int(acad_pid), "servers": 1, "shared": False, "others": []}


def register_server(
    acad_pid: int, *, pid: int | None = None, state_dir: Path | None = None
) -> Path | None:
    """Record that server ``pid`` (default this process) is attached to AutoCAD
    ``acad_pid``; the file's path, or None when there is no registry."""
    from backends.journal_store import process_start_token

    root = seats_root(state_dir)
    if root is None:
        return None
    owner = os.getpid() if pid is None else int(pid)
    folder = root / str(int(acad_pid))
    path = folder / f"{owner}.json"
    record = {
        "pid": owner,
        "token": process_start_token(owner),
        "acad_pid": int(acad_pid),
        "registered_at": time.time(),
    }
    try:
        folder.mkdir(parents=True, exist_ok=True)
        tmp = folder / f"{owner}.json.tmp"
        tmp.write_text(json.dumps(record), encoding="utf-8")
        os.replace(tmp, path)
    except OSError as exc:
        log.warning("seat registry: %s not written: %s", path, exc)
        return None
    return path


def unregister_server(
    acad_pid: int, *, pid: int | None = None, state_dir: Path | None = None
) -> None:
    """Remove a registration (this process's by default); never raises."""
    root = seats_root(state_dir)
    if root is None:
        return
    owner = os.getpid() if pid is None else int(pid)
    try:
        (root / str(int(acad_pid)) / f"{owner}.json").unlink(missing_ok=True)
    except OSError as exc:
        log.debug("seat registry: unregister %s/%s: %s", acad_pid, owner, exc)


def _read(path: Path) -> tuple[int, str | None] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return int(data["pid"]), (data.get("token") or None)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def seat_report(acad_pid: int | None, *, state_dir: Path | None = None) -> dict | None:
    """``{acad_pid, servers, shared, others}`` for AutoCAD ``acad_pid``.

    ``servers`` counts this process plus every other live registration;
    ``others`` lists their pids, sorted. None when ``acad_pid`` is None (no
    AutoCAD attached, or the headless engine).
    """
    if acad_pid is None:
        return None
    from backends.journal_store import owner_alive

    root = seats_root(state_dir)
    if root is None:
        return _alone(acad_pid)
    folder = root / str(int(acad_pid))
    me = os.getpid()
    others: set[int] = set()
    try:
        entries = sorted(folder.glob("*.json"))
    except OSError:
        entries = []
    for path in entries:
        row = _read(path)
        if row is None:
            # Unreadable: judged by the pid in its name, without a token.
            try:
                row = (int(path.stem), None)
            except ValueError:
                continue
        pid, token = row
        if not owner_alive(pid, token):
            try:
                path.unlink(missing_ok=True)
            except OSError as exc:
                log.debug("seat registry: %s not removed: %s", path, exc)
            continue
        if pid != me:
            others.add(pid)
    ordered = sorted(others)
    return {
        "acad_pid": int(acad_pid),
        "servers": 1 + len(ordered),
        "shared": bool(ordered),
        "others": ordered,
    }


# ── this process's registrations ────────────────────────────────────────────

_REGISTERED: set[int] = set()


def register_once(acad_pid: int | None) -> None:
    """Register this process for ``acad_pid`` the first time it is seen.

    Called by the live engine when it learns which AutoCAD it is attached to;
    the files are removed again at a clean exit (a killed server's file is
    removed by the next ``seat_report``).
    """
    if acad_pid is None or int(acad_pid) in _REGISTERED:
        return
    _REGISTERED.add(int(acad_pid))
    try:
        register_server(int(acad_pid))
    except Exception as exc:  # noqa: BLE001 - evidence, never a reason to fail
        log.warning("seat registry: register %s failed: %s", acad_pid, exc)


@atexit.register
def _unregister_all() -> None:
    for acad_pid in list(_REGISTERED):
        unregister_server(acad_pid)
