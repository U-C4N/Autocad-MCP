"""AC11: ``autocad-mcp doctor`` - one read-only report of the machine's setup.

``doctor.run_checks`` returns ``{ok, version, checks}``, one row per check;
``doctor.main`` prints it (``--json``, ``--redact``, ``--live``) and exits 1
when any check fails; ``cli.main`` dispatches ``doctor`` / ``try`` and
otherwise starts the server exactly as before; ``system_status(detail="doctor")``
carries the same report in-server.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import cli
import doctor

ROOT = Path(__file__).resolve().parent.parent

CHECK_IDS = [
    "python",
    "package",
    "autocad_installs",
    "autocad_running",
    "accoreconsole",
    "oda_converter",
    "state_dir",
    "seat",
    "env",
    "clients",
    "uv",
]
STATUSES = {"ok", "warn", "fail", "skip"}
SEVERITY = {"ok": 0, "skip": 0, "warn": 1, "fail": 2}


def _check(report: dict, check_id: str) -> dict:
    return next(row for row in report["checks"] if row["id"] == check_id)


def _home(tmp_path: Path) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    return home


def _env(home: Path, state_dir: Path, **extra: str) -> dict:
    env = {
        "APPDATA": str(home / "AppData" / "Roaming"),
        "LOCALAPPDATA": str(home / "AppData" / "Local"),
        "ACADMCP_STATE_DIR": str(state_dir),
        "PATH": os.environ.get("PATH", ""),
        "AUTOCAD_MCP_BACKEND": "ezdxf",
    }
    env.update(extra)
    return env


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _ours(command: str | None = None, **extra) -> dict:
    entry = {"command": command or sys.executable, "args": ["-m", "autocad-mcp-pro"]}
    entry.update(extra)
    return entry


def _all_five(home: Path) -> None:
    # Claude Desktop's folder depends on the platform (doctor._client_files):
    # %APPDATA% on Windows, Application Support on macOS, ~/.config elsewhere.
    for root in (
        home / "AppData" / "Roaming",
        home / "Library" / "Application Support",
        home / ".config",
    ):
        _write(
            root / "Claude" / "claude_desktop_config.json",
            json.dumps({"mcpServers": {"acad": _ours()}}),
        )
    _write(home / ".claude.json", json.dumps({"mcpServers": {"acad": _ours()}}))
    _write(home / ".cursor" / "mcp.json", json.dumps({"mcpServers": {"acad": _ours()}}))
    exe = sys.executable.replace("\\", "\\\\")
    _write(
        home / ".codex" / "config.toml",
        f'[mcp_servers.acad]\ncommand = "{exe}"\nargs = ["-m", "autocad-mcp-pro"]\n',
    )
    _write(
        home / ".config" / "opencode" / "opencode.json",
        json.dumps(
            {
                "mcp": {
                    "acad": {
                        "type": "local",
                        "command": [sys.executable, "-m", "autocad-mcp-pro"],
                    }
                }
            }
        ),
    )


# ── the report's shape ──────────────────────────────────────────────────────


def test_report_has_every_check_in_order(tmp_path, outside_repo_dir):
    home = _home(tmp_path)
    report = doctor.run_checks(env=_env(home, outside_repo_dir), home=home)

    assert set(report) >= {"ok", "version", "checks"}
    assert [row["id"] for row in report["checks"]] == CHECK_IDS
    for row in report["checks"]:
        assert set(row) >= {"id", "status", "summary", "detail", "fix"}
        assert row["status"] in STATUSES, row
    assert report["ok"] is not any(row["status"] == "fail" for row in report["checks"])
    json.dumps(report)  # serialisable as it stands


def test_a_check_that_raises_reports_fail_and_never_crashes(
    tmp_path, outside_repo_dir, monkeypatch
):
    def boom(ctx):
        raise RuntimeError("probe exploded")

    monkeypatch.setitem(doctor.CHECKS, "uv", boom)
    home = _home(tmp_path)
    report = doctor.run_checks(env=_env(home, outside_repo_dir), home=home)

    row = _check(report, "uv")
    assert row["status"] == "fail"
    assert "probe exploded" in row["summary"]
    assert report["ok"] is False


# ── environment values ──────────────────────────────────────────────────────


def test_env_check_fails_on_a_misspelt_cad_launch(tmp_path, outside_repo_dir):
    home = _home(tmp_path)
    report = doctor.run_checks(env=_env(home, outside_repo_dir, CAD_LAUNCH="sometimes"), home=home)

    row = _check(report, "env")
    assert row["status"] == "fail"
    assert "CAD_LAUNCH" in row["summary"] + json.dumps(row["detail"])
    assert os.environ.get("CAD_LAUNCH") != "sometimes"  # the patch was undone


def test_env_check_warns_on_an_unknown_lisp_policy(tmp_path, outside_repo_dir):
    home = _home(tmp_path)
    report = doctor.run_checks(env=_env(home, outside_repo_dir, LISP_POLICY="bogus"), home=home)

    row = _check(report, "env")
    assert SEVERITY[row["status"]] >= SEVERITY["warn"]
    assert "LISP_POLICY" in json.dumps(row)


def test_env_check_is_ok_on_a_clean_environment(tmp_path, outside_repo_dir):
    home = _home(tmp_path)
    report = doctor.run_checks(env=_env(home, outside_repo_dir), home=home)

    assert _check(report, "env")["status"] == "ok"


# ── MCP client configs ──────────────────────────────────────────────────────


def test_five_clients_launching_this_server_warn_and_are_all_listed(tmp_path, outside_repo_dir):
    home = _home(tmp_path)
    _all_five(home)
    report = doctor.run_checks(env=_env(home, outside_repo_dir), home=home)

    row = _check(report, "clients")
    assert row["status"] == "warn", row
    clients = {entry["client"] for entry in row["detail"]["entries"]}
    assert clients == {"claude_desktop", "claude_code", "cursor", "codex", "opencode"}
    assert "5" in row["summary"]


def test_one_client_entry_alone_is_ok(tmp_path, outside_repo_dir):
    home = _home(tmp_path)
    _write(home / ".cursor" / "mcp.json", json.dumps({"mcpServers": {"acad": _ours()}}))
    report = doctor.run_checks(env=_env(home, outside_repo_dir), home=home)

    row = _check(report, "clients")
    assert row["status"] == "ok", row
    assert [entry["client"] for entry in row["detail"]["entries"]] == ["cursor"]


def test_an_entry_for_another_server_is_not_ours(tmp_path, outside_repo_dir):
    home = _home(tmp_path)
    _write(
        home / ".cursor" / "mcp.json",
        json.dumps(
            {
                "mcpServers": {
                    "acad": _ours(),
                    "other": {"command": "node", "args": ["some-other-server.js"]},
                }
            }
        ),
    )
    report = doctor.run_checks(env=_env(home, outside_repo_dir), home=home)

    row = _check(report, "clients")
    assert row["status"] == "ok"
    assert [entry["name"] for entry in row["detail"]["entries"]] == ["acad"]


def test_a_missing_command_fails(tmp_path, outside_repo_dir):
    home = _home(tmp_path)
    _write(
        home / ".cursor" / "mcp.json",
        json.dumps({"mcpServers": {"acad": _ours("definitely-missing-cmd-xyz")}}),
    )
    report = doctor.run_checks(env=_env(home, outside_repo_dir), home=home)

    row = _check(report, "clients")
    assert row["status"] == "fail", row
    assert "definitely-missing-cmd-xyz" in json.dumps(row)
    assert report["ok"] is False


def test_env_values_of_a_client_entry_never_reach_the_report(tmp_path, outside_repo_dir):
    home = _home(tmp_path)
    _write(
        home / ".claude.json",
        json.dumps({"mcpServers": {"acad": _ours(env={"SECRET_TOKEN": "s3cr3t"})}}),
    )
    report = doctor.run_checks(env=_env(home, outside_repo_dir), home=home)

    text = json.dumps(report)
    assert "s3cr3t" not in text
    entry = _check(report, "clients")["detail"]["entries"][0]
    assert entry["env_keys"] == ["SECRET_TOKEN"]


# ── the state folder ────────────────────────────────────────────────────────


def test_a_large_journal_warns(tmp_path, outside_repo_dir, monkeypatch):
    monkeypatch.setattr(doctor, "JOURNAL_WARN_BYTES", 1000)
    (outside_repo_dir / "journal.sqlite3").write_bytes(b"\0" * 2000)
    home = _home(tmp_path)
    report = doctor.run_checks(env=_env(home, outside_repo_dir), home=home)

    row = _check(report, "state_dir")
    assert row["status"] == "warn", row
    assert row["detail"]["journal_bytes"] == 2000


def test_a_small_journal_is_ok(tmp_path, outside_repo_dir):
    (outside_repo_dir / "journal.sqlite3").write_bytes(b"\0" * 2000)
    home = _home(tmp_path)
    report = doctor.run_checks(env=_env(home, outside_repo_dir), home=home)

    assert _check(report, "state_dir")["status"] == "ok"


def test_the_doctor_writes_nothing(tmp_path, outside_repo_dir):
    home = _home(tmp_path)
    _all_five(home)
    before = sorted(p for p in tmp_path.rglob("*")) + sorted(outside_repo_dir.rglob("*"))
    doctor.run_checks(env=_env(home, outside_repo_dir), home=home)
    after = sorted(p for p in tmp_path.rglob("*")) + sorted(outside_repo_dir.rglob("*"))

    assert after == before


# ── the command line ────────────────────────────────────────────────────────


def _cli_env(monkeypatch, home: Path, state_dir: Path, user: str) -> None:
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("APPDATA", str(home / "AppData" / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(home / "AppData" / "Local"))
    monkeypatch.setenv("ACADMCP_STATE_DIR", str(state_dir))
    monkeypatch.setenv("USERNAME", user)
    monkeypatch.setenv("USER", user)
    for name in ("CAD_LAUNCH", "CAD_SEAT", "LISP_POLICY"):
        monkeypatch.delenv(name, raising=False)


def test_main_json_prints_parseable_json(tmp_path, outside_repo_dir, monkeypatch, capsys):
    home = _home(tmp_path)
    _cli_env(monkeypatch, home, outside_repo_dir, "zzdoctoruser")
    rc = doctor.main(["--json"])

    report = json.loads(capsys.readouterr().out)
    assert [row["id"] for row in report["checks"]] == CHECK_IDS
    assert rc == (0 if report["ok"] else 1)


def test_main_redact_hides_home_and_user(tmp_path, outside_repo_dir, monkeypatch, capsys):
    user = "zzdoctoruser"
    home = tmp_path / user / "home"
    home.mkdir(parents=True)
    _cli_env(monkeypatch, home, outside_repo_dir, user)
    _write(home / ".cursor" / "mcp.json", json.dumps({"mcpServers": {"acad": _ours()}}))

    doctor.main(["--json", "--redact"])
    out = capsys.readouterr().out
    report = json.loads(out)

    assert str(home) not in out
    assert str(home).replace("\\", "\\\\") not in out
    assert str(home).replace("\\", "/") not in out
    assert user not in out.lower()
    entry = _check(report, "clients")["detail"]["entries"][0]
    assert entry["path"].startswith("~")

    # the text form too
    doctor.main(["--redact"])
    text = capsys.readouterr().out
    assert str(home) not in text and user not in text.lower()
    assert "<user>" in out or "~" in out


def test_main_exit_code_follows_fail(tmp_path, outside_repo_dir, monkeypatch, capsys):
    home = _home(tmp_path)
    _cli_env(monkeypatch, home, outside_repo_dir, "zzdoctoruser")
    for check_id in CHECK_IDS:
        monkeypatch.setitem(
            doctor.CHECKS, check_id, lambda ctx, i=check_id: doctor.Row(i, "ok", "fine")
        )
    assert doctor.main(["--json"]) == 0
    capsys.readouterr()

    monkeypatch.setitem(doctor.CHECKS, "uv", lambda ctx: doctor.Row("uv", "warn", "meh"))
    assert doctor.main(["--json"]) == 0
    capsys.readouterr()

    monkeypatch.setitem(doctor.CHECKS, "uv", lambda ctx: doctor.Row("uv", "fail", "bad"))
    assert doctor.main(["--json"]) == 1
    capsys.readouterr()


def test_live_without_pywin32_or_autocad_never_crashes(tmp_path, outside_repo_dir, monkeypatch):
    monkeypatch.setattr(
        doctor,
        "_get_active_object",
        lambda progid: (_ for _ in ()).throw(ImportError("no pywin32")),
    )
    home = _home(tmp_path)
    report = doctor.run_checks(live=True, env=_env(home, outside_repo_dir), home=home)

    row = _check(report, "autocad_running")
    assert row["status"] == "skip", row
    assert "pywin32" in row["summary"]


def test_live_reports_version_quiescence_and_documents(tmp_path, outside_repo_dir, monkeypatch):
    class _State:
        IsQuiescent = True

    class _Docs:
        Count = 2

    class _App:
        Version = "25.1s (LMS Tech)"
        Documents = _Docs()

        def GetAcadState(self):
            return _State()

    monkeypatch.setattr(doctor, "_get_active_object", lambda progid: _App())
    home = _home(tmp_path)
    report = doctor.run_checks(live=True, env=_env(home, outside_repo_dir), home=home)

    row = _check(report, "autocad_running")
    assert row["status"] == "ok", row
    assert row["detail"]["live"] == {
        "version": "25.1s (LMS Tech)",
        "quiescent": True,
        "documents": 2,
    }


def test_cli_doctor_runs_without_importing_the_server(outside_repo_dir):
    env = dict(os.environ)
    env["ACADMCP_STATE_DIR"] = str(outside_repo_dir)
    env.pop("CAD_LAUNCH", None)
    code = (
        "import cli, sys; rc = cli.main(['doctor', '--json']); "
        "print('server' in sys.modules, file=sys.stderr); sys.exit(rc)"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )

    report = json.loads(proc.stdout)
    assert [row["id"] for row in report["checks"]] == CHECK_IDS
    assert proc.stderr.strip().splitlines()[-1] == "False", proc.stderr
    assert proc.returncode == (0 if report["ok"] else 1)


@pytest.mark.parametrize("argv", [[], ["--transport", "stdio"]])
def test_cli_without_a_subcommand_starts_the_server(argv, monkeypatch):
    import server

    calls = []
    monkeypatch.setattr(server, "main", lambda: calls.append(list(sys.argv)))
    monkeypatch.setattr(sys, "argv", ["autocad-mcp", *argv])

    cli.main(argv)

    assert calls == [["autocad-mcp", *argv]]


# ── in-server ───────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_system_status_detail_doctor_carries_the_checks():
    from fastmcp import Client

    import server

    async with Client(server.mcp) as client:
        status = (await client.call_tool("system_status", {"detail": "doctor"})).structured_content

    assert [row["id"] for row in status["doctor"]["checks"]] == CHECK_IDS
    assert "doctor" not in (await _plain_status())


async def _plain_status() -> dict:
    from fastmcp import Client

    import server

    async with Client(server.mcp) as client:
        return (await client.call_tool("system_status", {})).structured_content
