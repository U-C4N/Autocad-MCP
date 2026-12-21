"""#28: the seat registry - which MCP servers share one AutoCAD - and CAD_SEAT.

Every live server that attaches to an AutoCAD writes one file
``<state>/seats/<acad_pid>/<pid>.json`` holding its pid and process start token;
``seat_report`` counts only the registrations whose owner still runs (the
journal's ``owner_alive`` rule) and deletes the rest. ``CAD_SEAT=guard`` refuses
the four document-switching tools while another live server shares the seat;
``warn`` (the default) runs them and says so.
"""

from __future__ import annotations

import os
import subprocess
import sys

import ezdxf
import pytest
from fastmcp import Client

import config
import server
from backends import seat
from backends.ezdxf_backend import EzdxfBackend

# ── the registry ────────────────────────────────────────────────────────────


@pytest.fixture
def child():
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        yield proc
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


def test_this_process_alone_is_one_unshared_server(tmp_path):
    path = seat.register_server(4242, state_dir=tmp_path)
    assert path is not None and path.is_file()
    assert path == tmp_path / "seats" / "4242" / f"{os.getpid()}.json"
    assert seat.seat_report(4242, state_dir=tmp_path) == {
        "acad_pid": 4242,
        "servers": 1,
        "shared": False,
        "others": [],
    }


def test_a_live_second_server_shares_the_seat_until_it_dies(tmp_path, child):
    seat.register_server(4242, state_dir=tmp_path)
    child_file = seat.register_server(4242, pid=child.pid, state_dir=tmp_path)
    assert child_file is not None and child_file.is_file()
    report = seat.seat_report(4242, state_dir=tmp_path)
    assert report == {"acad_pid": 4242, "servers": 2, "shared": True, "others": [child.pid]}

    child.kill()
    child.wait()
    report = seat.seat_report(4242, state_dir=tmp_path)
    assert report == {"acad_pid": 4242, "servers": 1, "shared": False, "others": []}
    assert not child_file.exists(), "a dead server's registration is removed"


def test_a_registration_for_a_process_that_is_not_running_is_never_counted(tmp_path):
    done = subprocess.Popen([sys.executable, "-c", "pass"])
    done.wait()
    seat.register_server(4242, state_dir=tmp_path)
    seat.register_server(4242, pid=done.pid, state_dir=tmp_path)
    report = seat.seat_report(4242, state_dir=tmp_path)
    assert report["servers"] == 1 and report["shared"] is False and report["others"] == []


def test_another_autocad_is_another_seat(tmp_path, child):
    seat.register_server(4242, state_dir=tmp_path)
    seat.register_server(5151, pid=child.pid, state_dir=tmp_path)
    assert seat.seat_report(4242, state_dir=tmp_path)["shared"] is False
    assert seat.seat_report(5151, state_dir=tmp_path)["others"] == [child.pid]


def test_no_autocad_pid_is_no_report(tmp_path):
    assert seat.seat_report(None, state_dir=tmp_path) is None


def test_no_state_folder_means_no_registry(monkeypatch):
    from backends import atomic_write

    monkeypatch.setattr(atomic_write, "state_dir", lambda *a, **k: None)
    assert seat.register_server(4242) is None
    assert seat.seat_report(4242) == {
        "acad_pid": 4242,
        "servers": 1,
        "shared": False,
        "others": [],
    }


# ── CAD_SEAT ────────────────────────────────────────────────────────────────


def test_cad_seat_parses_like_cad_launch(monkeypatch):
    assert config.parse_cad_seat(None) == "warn"
    assert config.parse_cad_seat("") == "warn"
    assert config.parse_cad_seat("GUARD") == "guard"
    with pytest.raises(ValueError) as refused:
        config.parse_cad_seat("sometimes")
    assert "warn" in str(refused.value) and "guard" in str(refused.value)
    monkeypatch.setenv("CAD_SEAT", "guard")
    assert config.settings.cad_seat == "guard"
    monkeypatch.delenv("CAD_SEAT")
    assert config.settings.cad_seat == "warn"


# ── through the server ──────────────────────────────────────────────────────

SHARED = {"acad_pid": 4242, "servers": 3, "shared": True, "others": [111, 222]}


@pytest.fixture
def shared_seat(monkeypatch):
    monkeypatch.setattr(EzdxfBackend, "seat_report", lambda self: dict(SHARED), raising=False)


@pytest.fixture
def backend_calls(monkeypatch):
    """Record whether the four document methods are reached."""
    calls: list[str] = []
    for name in ("drawing_new", "drawing_open", "document_activate", "document_close"):
        original = getattr(EzdxfBackend, name)

        def make(name=name, original=original):
            async def recorded(self, *args, **kwargs):
                calls.append(name)
                return await original(self, *args, **kwargs)

            return recorded

        monkeypatch.setattr(EzdxfBackend, name, make())
    return calls


@pytest.mark.asyncio
async def test_status_carries_no_seat_headless():
    async with Client(server.mcp) as client:
        status = (await client.call_tool("system_status", {})).structured_content
        assert status["backend"] == "ezdxf"
        assert "seat" in status and status["seat"] is None


@pytest.mark.asyncio
async def test_guard_refuses_the_four_document_tools_before_the_backend(
    tmp_path, monkeypatch, shared_seat, backend_calls
):
    existing = tmp_path / "existing.dxf"
    ezdxf.new().saveas(existing)
    monkeypatch.setenv("CAD_SEAT", "guard")
    cases = {
        "drawing_new": {},
        "drawing_open": {"path": str(existing)},
        "document_activate": {"name_or_path": "untitled-1"},
        "document_close": {"discard": True},
    }
    async with Client(server.mcp) as client:
        for tool, args in cases.items():
            result = await client.call_tool(tool, args, raise_on_error=False)
            assert result.is_error is True, tool
            payload = result.structured_content
            assert payload["kind"] == "seat_shared", (tool, payload)
            assert payload["category"] == "policy"
            assert payload["retryable"] is False
            assert "CAD_SEAT=warn" in payload["hint"]
            assert "2" in payload["message"], payload["message"]
    assert backend_calls == [], "refused before any backend call"


@pytest.mark.asyncio
async def test_warn_runs_and_says_the_seat_is_shared(monkeypatch, shared_seat):
    monkeypatch.setenv("CAD_SEAT", "warn")
    async with Client(server.mcp) as client:
        result = await client.call_tool("drawing_new", {})
        payload = result.structured_content
        assert payload["seat"]["shared"] is True
        assert payload["seat"]["others"] == [111, 222]
        warnings = payload.get("warnings") or []
        assert any("2 other" in w for w in warnings), warnings


@pytest.mark.asyncio
async def test_an_unshared_seat_changes_nothing(monkeypatch):
    lone = {"acad_pid": 4242, "servers": 1, "shared": False, "others": []}
    monkeypatch.setattr(EzdxfBackend, "seat_report", lambda self: dict(lone), raising=False)
    monkeypatch.setenv("CAD_SEAT", "guard")
    async with Client(server.mcp) as client:
        payload = (await client.call_tool("drawing_new", {})).structured_content
        assert "seat" not in payload
        assert not payload.get("warnings")
