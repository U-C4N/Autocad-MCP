"""The live engine's connection honesty (#35, #27, #22).

* #35: a COM error that means AutoCAD closed, restarted or dropped the
  connection drops the cached Application proxy and is typed
  ``cad_connection_lost`` - ``refused`` when the job never reached the
  document, ``unknown_commit`` when a mutating job had reached it.
* #27: after a call is abandoned at ``COM_CALL_TIMEOUT`` every later ``_run``
  is refused at once (``application_busy``) for as long as the abandoned job
  still runs, instead of queueing work into AutoCAD behind it.
* #22: ``analysis_entities_in_region`` selects with ``Select(1, p1, p2)``
  (acSelectionSetCrossing); ``SelectCrossing`` is not an ActiveX member.

Like ``tests/test_com_timeout.py``: a plain ``ThreadPoolExecutor`` stands in for
the COM apartment, fake objects for AutoCAD; no win32 call is made.
"""

from __future__ import annotations

import asyncio
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

import backends.com_backend as cb
import config
import server
from backends.com_backend import ComBackend
from engineering import errors
from engineering.errors import ApplicationBusyError, CadConnectionLostError

pytestmark = pytest.mark.asyncio

#: The seven HRESULTs that mean the connection, not the call, failed.
CONNECTION_LOST = (
    -2147221246,  # 0x80040102
    -2147221005,  # 0x800401F3
    -2147417842,  # 0x8001010E
    -2147417848,  # RPC_E_DISCONNECTED
    -2147023174,  # RPC_S_SERVER_UNAVAILABLE
    -2147023170,  # RPC_S_CALL_FAILED
    -2147220995,  # CO_E_OBJNOTCONNECTED
)


class _FakeComError(Exception):
    """Stands in for ``pywintypes.com_error``: ``args[0]`` is the HRESULT."""


@pytest.fixture
def com_backend(monkeypatch):
    """A ComBackend wired to a real (AutoCAD-free) single-thread executor."""
    monkeypatch.setattr(cb, "_COM_ERROR", (_FakeComError,))
    b = ComBackend()
    b._executor = ThreadPoolExecutor(max_workers=1)
    b._connected = True
    yield b
    if b._executor is not None:
        b._executor.shutdown(wait=False)
        b._executor = None


@pytest.fixture
def drops(monkeypatch):
    """Count ``_drop_app`` calls (the real one still runs)."""
    calls = []
    real = cb._drop_app

    def counting():
        calls.append(1)
        real()

    monkeypatch.setattr(cb, "_drop_app", counting)
    return calls


async def _as_mutating(backend, job):
    """Run ``job`` through ``_run`` inside a ``_mutating`` call."""

    async def _call(self):
        return await self._run(job)

    return await cb._mutating(_call)(backend)


class _App:
    class Documents:
        Count = 1


def _fake_seat(monkeypatch, backend):
    """``_acad_doc()`` really runs, its guard answering with a fake document."""
    app = _App()
    doc = object()
    monkeypatch.setattr(cb, "_acad_app", lambda: app)
    monkeypatch.setattr(backend, "_guard", lambda _app: doc)
    monkeypatch.setattr(backend, "_edit_counter_end", lambda _app: None)
    return doc


# ── (1) the connection-lost HRESULTs ─────────────────────────────────────────


async def test_one_constant_holds_the_seven_codes():
    assert cb._CONNECTION_LOST == frozenset(CONNECTION_LOST)
    assert cb._NOT_A_HANDLE_ANSWER == frozenset({cb._RPC_E_CALL_REJECTED}) | cb._CONNECTION_LOST


@pytest.mark.parametrize("hr", CONNECTION_LOST)
async def test_a_drop_before_the_document_is_refused(com_backend, drops, monkeypatch, hr):
    def lost():
        raise _FakeComError(hr, "The RPC server is unavailable.", None, None)

    monkeypatch.setattr(cb, "_acad_doc", lost)
    monkeypatch.setitem(cb._COM_STATE, "app", object())

    def job():
        cb._acad_doc()
        return "never"

    with pytest.raises(CadConnectionLostError) as raised:
        await _as_mutating(com_backend, job)

    assert len(drops) == 1, "the cached Application proxy is dropped once"
    assert "app" not in cb._COM_STATE
    assert com_backend._connected is False
    assert raised.value.record_state == "refused", "the job never reached the document"
    assert raised.value.hresult == hr
    assert isinstance(raised.value, RuntimeError)
    row = errors.classify(raised.value)
    assert row["kind"] == "cad_connection_lost"
    assert errors.describe(row["kind"]).category == "dependency"
    assert row["record_state"] == "refused"
    assert "reattach" in str(raised.value)


@pytest.mark.parametrize("hr", CONNECTION_LOST)
async def test_a_drop_after_the_document_in_a_mutating_call_may_have_landed(
    com_backend, drops, monkeypatch, hr
):
    _fake_seat(monkeypatch, com_backend)

    def job():
        cb._acad_doc()  # the guard passed: the job reached the document
        raise _FakeComError(hr, "The object invoked has disconnected.", None, None)

    with pytest.raises(CadConnectionLostError) as raised:
        await _as_mutating(com_backend, job)

    assert len(drops) == 1
    assert raised.value.record_state == "unknown_commit"
    assert errors.classify(raised.value)["kind"] == "cad_connection_lost"


async def test_a_drop_after_the_document_in_a_read_wrote_nothing(com_backend, drops, monkeypatch):
    _fake_seat(monkeypatch, com_backend)

    def job():
        cb._acad_doc()
        raise _FakeComError(-2147417848, "The object invoked has disconnected.", None, None)

    with pytest.raises(CadConnectionLostError) as raised:
        await com_backend._run(job)

    assert len(drops) == 1
    assert raised.value.record_state == "refused", "a read writes nothing"


async def test_another_com_error_is_not_a_lost_connection(com_backend, drops):
    def job():
        raise _FakeComError(-2145386484, "Invalid input", None, None)

    with pytest.raises(RuntimeError) as raised:
        await com_backend._run(job)

    assert not isinstance(raised.value, CadConnectionLostError)
    assert drops == []
    assert com_backend._connected is True


@pytest.mark.parametrize("hr", CONNECTION_LOST)
async def test_a_handle_lookup_keeps_a_lost_connection(monkeypatch, hr):
    monkeypatch.setattr(cb, "_COM_ERROR", (_FakeComError,))

    class _Doc:
        def HandleToObject(self, handle):
            raise _FakeComError(hr, "gone", None, None)

    with pytest.raises(_FakeComError):
        cb._handle_to_object(_Doc(), "1A")


# ── (2) the abandoned job ────────────────────────────────────────────────────


async def test_an_abandoned_job_refuses_every_later_call_until_it_ends(com_backend, monkeypatch):
    monkeypatch.setattr(config.settings, "com_call_timeout", 0.2)
    release = threading.Event()
    entered = threading.Event()

    def _hang():
        entered.set()
        release.wait(10.0)
        return "late"

    _hang.__qualname__ = "ComBackend.entity_move.<locals>._sync"

    assert com_backend.abandoned_job() is None
    try:
        with pytest.raises(RuntimeError, match="did not respond"):
            await com_backend._run(_hang)
        assert entered.is_set()

        job = com_backend.abandoned_job()
        assert job is not None
        assert set(job) == {"tool", "operation_id", "since", "seconds"}
        assert job["tool"] == "entity_move"
        assert job["seconds"] >= 0

        ran = []
        started = time.monotonic()
        with pytest.raises(ApplicationBusyError) as raised:
            await com_backend._run(lambda: ran.append(1))
        assert time.monotonic() - started < 1.0, "refused at once, not queued"
        assert ran == [], "nothing was handed to AutoCAD"
        message = str(raised.value)
        assert "entity_move" in message
        assert " s " in message or "s ago" in message
        assert errors.classify(raised.value)["kind"] == "application_busy"
    finally:
        release.set()

    deadline = time.monotonic() + 5
    while com_backend.abandoned_job() is not None and time.monotonic() < deadline:
        await asyncio.sleep(0.02)
    assert com_backend.abandoned_job() is None, "cleared once the abandoned job returned"
    monkeypatch.setattr(config.settings, "com_call_timeout", 10)
    assert await asyncio.wait_for(com_backend._run(lambda: "fresh"), timeout=3) == "fresh"


# ── (3) the crossing selection ───────────────────────────────────────────────


async def test_entities_in_region_selects_crossing_with_select(com_backend, monkeypatch):
    calls = []

    class _SelectionSet:
        Count = 0

        def Select(self, mode, *points):
            calls.append(("Select", mode, points))

        def Delete(self):
            calls.append(("Delete",))

    class _Sets:
        def Add(self, name):
            return _SelectionSet()

    class _Doc:
        SelectionSets = _Sets()

    monkeypatch.setattr(cb, "_acad_doc", lambda: _Doc())
    monkeypatch.setattr(cb, "_apoint", lambda x, y, z=0.0: (x, y, z))

    assert await com_backend.analysis_entities_in_region(0, 0, 10, 5) == []
    assert not hasattr(_SelectionSet, "SelectCrossing")
    assert calls[0] == ("Select", 1, ((0, 0, 0.0), (10, 5, 0.0)))
    assert calls[-1] == ("Delete",)


# ── (4) system_status while a job is abandoned ───────────────────────────────


class _Ctx:
    def __init__(self, backend):
        self.lifespan_context = {"backend": backend}


class _BusyBackend:
    name = "com"

    async def system_status(self):
        raise ApplicationBusyError("entity_move was abandoned 3.2 s ago and still runs.")

    def abandoned_job(self):
        return {"tool": "entity_move", "operation_id": "op-1", "since": 1.0, "seconds": 3.2}


async def test_system_status_answers_while_a_job_is_abandoned():
    status = await server.system_status(ctx=_Ctx(_BusyBackend()))
    assert status["abandoned_job"]["tool"] == "entity_move"
    assert status["connected"] is False
    assert status["error_kind"] == "application_busy"
    assert status["server"] == "AutoCAD MCP Pro"


async def test_system_status_reports_no_abandoned_job_headless(tmp_path):
    from backends.ezdxf_backend import EzdxfBackend

    backend = EzdxfBackend()
    await backend.connect()
    status = await server.system_status(ctx=_Ctx(backend))
    assert "abandoned_job" in status and status["abandoned_job"] is None
