"""#29: ``system_run_lisp`` on COM never reports a value an earlier call left
in ``USERS1``.

The expression runs inside ``vl-catch-all-apply`` after a fresh
``!PENDING:<16 hex>`` sentinel is written to ``USERS1``, all in one
``SendCommand``; the result is tagged ``OK:`` or ``ERR:``. A raised expression
is ``LispRuntimeError`` (kind ``lisp_runtime_error``), a form that never ran
(the sentinel is still there) ``LispNotExecutedError`` (kind
``lisp_not_executed``). Driven through the real ``ComBackend.system_run_lisp``
with a fake document, the way tests/test_lisp_policy.py drives it.
"""

from __future__ import annotations

import re

import pytest

from engineering import errors
from security_lisp import read_forms

SENTINEL = re.compile(r'"(!PENDING:[0-9a-f]{16})"')


class _Doc:
    def __init__(self, on_send=None, users1=""):
        self.vars = {"CMDACTIVE": 0, "USERS1": users1}
        self.sent: list[str] = []
        self.on_send = on_send

    def GetVariable(self, name):  # noqa: N802 - ActiveX member
        return self.vars.get(name, 0)

    def SetVariable(self, name, value):  # noqa: N802 - ActiveX member
        self.vars[name] = value

    def SendCommand(self, text):  # noqa: N802 - ActiveX member
        self.sent.append(text)
        if self.on_send is not None:
            self.on_send(self, text)


def _backend(monkeypatch, doc):
    import backends.com_backend as cb
    from backends.com_backend import ComBackend

    monkeypatch.setattr(cb, "_acad_doc", lambda: doc)
    backend = ComBackend.__new__(ComBackend)

    async def run(fn, *args, **kwargs):
        return fn(*args, **kwargs)

    backend._run = run
    backend._safe_send_command = lambda d, text: d.SendCommand(text + "\n")
    return backend


def _sets(value):
    def on_send(doc, text):
        doc.vars["USERS1"] = value

    return on_send


@pytest.mark.asyncio
async def test_an_ok_tagged_value_is_returned_without_its_tag(monkeypatch):
    doc = _Doc(_sets("OK:42"))
    out = await _backend(monkeypatch, doc).system_run_lisp("(* 6 7)")
    assert out["ok"] is True and out["result"] == "42"


@pytest.mark.asyncio
async def test_an_err_tagged_value_is_a_lisp_runtime_error(monkeypatch):
    doc = _Doc(_sets("ERR:bad argument type: numberp: nil"))
    with pytest.raises(errors.LispRuntimeError) as caught:
        await _backend(monkeypatch, doc).system_run_lisp("(+ 1 nil)")
    assert "bad argument type" in str(caught.value)
    row = errors.classify(caught.value)
    assert row["kind"] == "lisp_runtime_error"
    assert "bad argument type" in row["message"]
    spec = errors.describe("lisp_runtime_error")
    assert spec.category == "input" and spec.retryable is False


@pytest.mark.asyncio
async def test_the_sentinel_left_in_place_is_lisp_not_executed(monkeypatch):
    def on_send(doc, text):
        # AutoCAD wrote the sentinel and then never reached the expression.
        doc.vars["USERS1"] = SENTINEL.search(text).group(1)

    doc = _Doc(on_send)
    with pytest.raises(errors.LispNotExecutedError) as caught:
        await _backend(monkeypatch, doc).system_run_lisp("(+ 1 2")
    row = errors.classify(caught.value)
    assert row["kind"] == "lisp_not_executed"
    spec = errors.describe("lisp_not_executed")
    assert spec.category == "input" and spec.retryable is False


@pytest.mark.asyncio
async def test_a_stale_value_is_never_returned(monkeypatch):
    def on_send(doc, text):
        # The sent text overwrites USERS1 with its sentinel before the
        # expression, so whatever came before is gone; nothing ran after it.
        sentinel = SENTINEL.search(text)
        assert sentinel is not None, text
        assert text.index(sentinel.group(0)) < text.index("(progn (+ 1 2))")
        doc.vars["USERS1"] = sentinel.group(1)

    doc = _Doc(on_send, users1="OK:old")
    with pytest.raises(errors.LispNotExecutedError):
        await _backend(monkeypatch, doc).system_run_lisp("(+ 1 2)")


@pytest.mark.asyncio
async def test_two_calls_write_two_different_sentinels(monkeypatch):
    doc = _Doc(_sets("OK:3"))
    backend = _backend(monkeypatch, doc)
    await backend.system_run_lisp("(+ 1 2)")
    await backend.system_run_lisp("(+ 1 2)")
    first, second = (SENTINEL.search(text).group(1) for text in doc.sent)
    assert first != second


@pytest.mark.asyncio
async def test_the_wrapper_is_one_send_command_that_reads(monkeypatch):
    doc = _Doc(_sets("OK:3"))
    await _backend(monkeypatch, doc).system_run_lisp("(+ 1 2)")
    (sent,) = doc.sent
    assert "(progn (+ 1 2))" in sent
    assert "vl-catch-all-apply" in sent
    assert '"OK:"' in sent and '"ERR:"' in sent
    read_forms(sent.rstrip("\n"))  # balanced


def test_both_kinds_are_declared_with_their_record_states():
    import server

    for kind, state in (("lisp_runtime_error", "failed"), ("lisp_not_executed", "refused")):
        assert kind in errors.ERROR_KINDS
        assert errors.ERROR_KINDS[-2:] == ("lisp_runtime_error", "lisp_not_executed")
        assert server._STATE_OF_KIND[kind] == state
        assert len(errors.describe(kind).hint) <= 90
