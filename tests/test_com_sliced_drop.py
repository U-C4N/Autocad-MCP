"""AC13: a connection drop inside a sliced bulk call (stage-1 review finding).

``entity_delete_many`` and ``entity_batch_create`` run in as many STA jobs as
the deadline needs (1.8-23). A drop met in a later job *before its own
bound-document guard* used to be judged on that job alone - ``refused``,
retryable, the revision unmoved - although an earlier job of the same call had
already written. The call's record is ``unknown_commit`` once any of its jobs
reached the document; a drop before any job reached it stays ``refused``.

The fake seat and its fixtures are tests/test_com_bulk_jobs.py's; the slice
budget is fixed and each item busy-waits, so every job takes exactly two items.
"""

from __future__ import annotations

import time

import pytest

try:
    import pywintypes
except ImportError:
    pywintypes = None

pytestmark = pytest.mark.skipif(pywintypes is None, reason="pywin32 builds the point VARIANTs")

from backends import com_backend as cb  # noqa: E402
from engineering import errors  # noqa: E402
from engineering.errors import CadConnectionLostError  # noqa: E402
from tests import test_com_bulk_jobs as bulk  # noqa: E402
from tests.test_com_space import _Block, _Entity  # noqa: E402

#: The fake seat and the backend on it, shared with tests/test_com_bulk_jobs.py.
seat = bulk.seat
com = bulk.com
_circles = bulk._circles
_model = bulk._model

RPC_E_DISCONNECTED = -2147417848

#: One slice's item budget, and the time each item takes: the first item stays
#: under the budget, the second crosses it, so a job takes exactly two items.
_BUDGET_S = 0.1
_ITEM_S = 0.06


def _busy(seconds: float) -> None:
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        pass


def _two_per_job(monkeypatch, cls, name) -> None:
    monkeypatch.setattr(cb, "_bulk_slice_budget", lambda: _BUDGET_S)
    original = getattr(cls, name)

    def slow(*args, **kwargs):
        _busy(_ITEM_S)
        return original(*args, **kwargs)

    monkeypatch.setattr(cls, name, slow)


def _drop_at_guard(com, nth: int) -> list[int]:
    """The ``nth`` guard from now on meets RPC_E_DISCONNECTED before it passes."""
    real = com._guard
    calls: list[int] = []

    def guard(app):
        calls.append(1)
        if len(calls) == nth:
            raise pywintypes.com_error(
                RPC_E_DISCONNECTED, "The object invoked has disconnected.", None, None
            )
        return real(app)

    com._guard = guard
    return calls


def _retryable(exc: BaseException) -> bool:
    row = errors.classify(exc)
    assert row["kind"] == "cad_connection_lost"
    return errors.annotate(row, row["record_state"])["retryable"]


async def _four_circles(com) -> list[str]:
    made = await com.entity_batch_create(_circles(4))
    return [row["handle"] for row in made["entities"]]


@pytest.mark.asyncio
async def test_delete_many_drop_in_the_second_job_is_unknown_commit(com, seat, monkeypatch):
    handles = await _four_circles(com)
    _two_per_job(monkeypatch, _Entity, "Delete")
    revision = com.document_identity()["revision"]
    _drop_at_guard(com, 2)

    with pytest.raises(CadConnectionLostError) as raised:
        await com.entity_delete_many(handles)

    assert [e.Handle for e in _model(seat)] == handles[2:], "the first job deleted two"
    assert raised.value.record_state == "unknown_commit"
    assert _retryable(raised.value) is False
    assert com.document_identity()["revision"] == revision + 1, "one call, one revision step"


@pytest.mark.asyncio
async def test_delete_many_drop_in_the_first_job_is_refused(com, seat, monkeypatch):
    handles = await _four_circles(com)
    _two_per_job(monkeypatch, _Entity, "Delete")
    revision = com.document_identity()["revision"]
    _drop_at_guard(com, 1)

    with pytest.raises(CadConnectionLostError) as raised:
        await com.entity_delete_many(handles)

    assert [e.Handle for e in _model(seat)] == handles, "nothing was deleted"
    assert raised.value.record_state == "refused"
    assert _retryable(raised.value) is True
    assert com.document_identity()["revision"] == revision


@pytest.mark.asyncio
async def test_batch_create_drop_in_the_second_job_is_unknown_commit(com, seat, monkeypatch):
    await com.system_get_variable("CMDECHO")  # binds the document
    _two_per_job(monkeypatch, _Block, "AddCircle")
    revision = com.document_identity()["revision"]
    _drop_at_guard(com, 2)

    with pytest.raises(CadConnectionLostError) as raised:
        await com.entity_batch_create(_circles(4))

    assert _model(seat).Count == 2, "the first job wrote two"
    assert raised.value.record_state == "unknown_commit"
    assert _retryable(raised.value) is False
    assert com.document_identity()["revision"] == revision + 1


@pytest.mark.asyncio
async def test_batch_create_drop_in_the_first_job_is_refused(com, seat, monkeypatch):
    await com.system_get_variable("CMDECHO")  # binds the document
    _two_per_job(monkeypatch, _Block, "AddCircle")
    revision = com.document_identity()["revision"]
    _drop_at_guard(com, 1)

    with pytest.raises(CadConnectionLostError) as raised:
        await com.entity_batch_create(_circles(4))

    assert _model(seat).Count == 0
    assert raised.value.record_state == "refused"
    assert _retryable(raised.value) is True
    assert com.document_identity()["revision"] == revision


@pytest.mark.asyncio
async def test_a_later_call_starts_with_nothing_reached(com, seat, monkeypatch):
    """The reach is the call's, not the backend's: a new call that drops before
    its first guard is refused even after an earlier call wrote."""
    await _four_circles(com)
    revision = com.document_identity()["revision"]
    _drop_at_guard(com, 1)
    with pytest.raises(CadConnectionLostError) as raised:
        await com.entity_batch_create(_circles(1))
    assert raised.value.record_state == "refused"
    assert com.document_identity()["revision"] == revision
