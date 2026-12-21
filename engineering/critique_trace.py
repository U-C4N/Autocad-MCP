"""The culprit of a critique finding: ``drawing_critique(trace=True)`` (AC3).

Every issue that names handles gets ``introduced_by``: the newest durable
journal row whose change summary (``backends/change_sets.py``) *added* one of
them - the call that created the entity - as
``{operation_id, tool, seq, label, checkpoint_before}``. The journal records
what a call added and deleted, not what it modified, so a later edit (a colour
set by ``entity_modify_where``, a move) is never named: the answer is the
creating call. An issue whose handles no row added (an entity drawn by the
operator, by another program, or before the journal existed) gets
``introduced_by: None`` and ``trace_reason: "not_in_journal"`` - never a guess.
An issue that names no handle is returned unchanged.

``history(handle)`` is the caller's reader: rows newest first, each with
``operation_id`` (or ``op``), ``tool``, ``seq``, ``label``,
``checkpoint_before`` and ``changes_json`` (or a parsed ``changes``) - the
durable journal's ``history(document_id, handle=...)`` rows.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Any

__all__ = ["NOT_IN_JOURNAL", "added_handles", "issue_handles", "trace_issues"]

NOT_IN_JOURNAL = "not_in_journal"


def issue_handles(issue: dict) -> list[str]:
    """The handles an issue names (its ``handles`` and ``detail.handles``), upper-case, once each."""
    seen: dict[str, None] = {}
    detail = issue.get("detail") if isinstance(issue.get("detail"), dict) else {}
    for source in (issue.get("handles"), detail.get("handles")):
        for handle in source or ():
            if isinstance(handle, str) and handle.strip():
                seen.setdefault(handle.strip().upper(), None)
    return list(seen)


def added_handles(row: dict) -> set[str]:
    """The handles a journal row's change summary added, upper-case."""
    changes = row.get("changes")
    if changes is None:
        text = row.get("changes_json")
        if not text:
            return set()
        try:
            changes = json.loads(text)
        except (TypeError, ValueError):
            return set()
    if not isinstance(changes, dict):
        return set()
    return {str(h).upper() for h in changes.get("added") or () if isinstance(h, str)}


def _culprit(row: dict) -> dict:
    return {
        "operation_id": row.get("operation_id", row.get("op")),
        "tool": row.get("tool"),
        "seq": row.get("seq"),
        "label": row.get("label"),
        "checkpoint_before": row.get("checkpoint_before"),
    }


async def trace_issues(
    issues: list[dict], history: Callable[[str], Awaitable[list[dict]]]
) -> list[dict]:
    """Copies of ``issues`` with ``introduced_by`` (module docstring); the input is not mutated."""
    found: dict[str, dict | None] = {}

    async def creator(handle: str) -> dict | None:
        if handle not in found:
            best = None
            for row in await history(handle) or ():
                if handle in added_handles(row):
                    best = row
                    break  # rows come newest first
            found[handle] = best
        return found[handle]

    out: list[dict] = []
    for issue in issues:
        handles = issue_handles(issue)
        copy: dict[str, Any] = dict(issue)
        if not handles:
            out.append(copy)
            continue
        newest = None
        for handle in handles:
            row = await creator(handle)
            if row is not None and (
                newest is None or (row.get("seq") or 0) > (newest.get("seq") or 0)
            ):
                newest = row
        if newest is None:
            copy["introduced_by"] = None
            copy["trace_reason"] = NOT_IN_JOURNAL
        else:
            copy["introduced_by"] = _culprit(newest)
        out.append(copy)
    return out
