"""Build ``discovery/evidence.json``: which tools a live smoke has exercised.

Every live COM smoke (``scripts/smoke_*.py``, run by ``scripts/live/run_all.py``)
drives the backend directly, not the MCP tools, so a smoke's pass says nothing
about a tool until the two are joined on what they both call. Both sides are
read by AST, never by importing or running anything:

* a **tool's entry points** are the backend methods it calls on ``_backend(ctx)``
  (or on a variable holding it) - ``backend.<method>`` - and the module-level
  functions outside server.py it hands the backend to - ``<module>.<function>``.
  A server.py helper that receives the backend or the tool's ``ctx`` is followed
  into, so its calls count as the tool's own.
* a **smoke's entry points** are the same calls on its backend (``h.backend``,
  ``self.backend``, a ``backend`` variable or a variable holding one), including
  through the ``scripts/live/harness.py`` methods it calls on its harness and the
  smoke's own functions it passes the backend to. A variable bound to a headless
  ``EzdxfBackend()`` inside a smoke is not its live backend and is not counted.

Generic reads both sides share (:data:`GENERIC_READS`: document identity,
``drawing_info``, entity reads) are not entry points of a writing tool - every
smoke makes them, so they would make any writer look measured.

The newest ``benchmarks/results/live/<release>/matrix.json`` gives each smoke's
newest row. A tool is ``pass`` when every entry point is reached by a smoke whose
newest row passed, ``partial`` when some are, ``fail`` when only failing rows
reach them, else ``unmeasured`` (no entry point, or none reached).

Usage::

    python scripts/build_evidence.py            # write discovery/evidence.json
    python scripts/build_evidence.py --check    # exit 1 if the committed file drifted
"""

from __future__ import annotations

import argparse
import ast
import functools
import json
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SERVER_PATH = ROOT / "server.py"
HARNESS_PATH = ROOT / "scripts" / "live" / "harness.py"
LIVE_DIR = ROOT / "benchmarks" / "results" / "live"
EVIDENCE_PATH = ROOT / "discovery" / "evidence.json"
EVIDENCE_REL_PATH = "discovery/evidence.json"
REGENERATE_COMMAND = "python scripts/build_evidence.py"

LIVE_STATES = ("pass", "partial", "fail", "unmeasured")

#: Reads every caller makes on the way to its real work (the capability map
#: included): never an entry point of a tool whose cost card is not ``read``.
GENERIC_READS = frozenset(
    {
        "backend.capabilities",
        "backend.document_identity",
        "backend.drawing_info",
        "backend.entity_get",
        "backend.entity_list",
        "backend.entity_fingerprints",
        "backend.entity_get_xdata",
    }
)

#: Names a smoke calls harness helpers on.
_HARNESS_NAMES = frozenset({"h", "harness", "self"})

_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)


# ── module reading ──────────────────────────────────────────────────────────


@functools.cache
def _parse(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _module_file(module: str) -> Path | None:
    base = ROOT.joinpath(*module.split("."))
    for candidate in (base.with_suffix(".py"), base / "__init__.py"):
        if candidate.is_file():
            return candidate
    return None


def _absolute(module: str | None, level: int, package: str) -> str:
    if not level:
        return module or ""
    parts = package.split(".") if package else []
    parts = parts[: len(parts) - (level - 1)] if level > 1 else parts
    return ".".join([*parts, module] if module else parts)


@functools.cache
def _qualify(module: str, name: str, depth: int = 0) -> str:
    """``module.name`` followed through re-exports to the module that defines it."""
    path = _module_file(module)
    if path is None or depth > 6:
        return f"{module}.{name}"
    tree = _parse(path)
    package = module if path.name == "__init__.py" else module.rpartition(".")[0]
    for node in tree.body:
        if isinstance(node, (*_FUNCS, ast.ClassDef)) and node.name == name:
            return f"{module}.{name}"
    for node in tree.body:
        if isinstance(node, ast.ImportFrom):
            source = _absolute(node.module, node.level, package)
            for alias in node.names:
                if (alias.asname or alias.name) == name:
                    return _qualify(source, alias.name, depth + 1)
    return f"{module}.{name}"


def _imports(nodes: Iterable[ast.AST], package: str) -> dict[str, tuple[str, str]]:
    """``alias -> ("func", qualified) | ("module", module)`` for every import in ``nodes``."""
    found: dict[str, tuple[str, str]] = {}
    for node in nodes:
        if isinstance(node, ast.ImportFrom):
            source = _absolute(node.module, node.level, package)
            for alias in node.names:
                local = alias.asname or alias.name
                if _module_file(f"{source}.{alias.name}") is not None:
                    found[local] = ("module", f"{source}.{alias.name}")
                else:
                    found[local] = ("func", _qualify(source, alias.name))
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    found[alias.asname] = ("module", alias.name)
    return found


# ── one function's calls ────────────────────────────────────────────────────


class _Module:
    """The call walker of one source module (server.py, a smoke or the harness)."""

    def __init__(
        self,
        path: Path,
        *,
        default_backend_names: frozenset[str],
        harness=None,
        attr_backend: bool = True,
    ):
        self.path = path
        self.attr_backend = attr_backend
        self.tree = _parse(path)
        rel = path.relative_to(ROOT).with_suffix("")
        self.name = ".".join(rel.parts)
        self.package = self.name.rpartition(".")[0]
        self.functions = {n.name: n for n in self.tree.body if isinstance(n, _FUNCS)}
        self.top_imports = _imports(
            [n for n in self.tree.body if isinstance(n, (ast.Import, ast.ImportFrom))],
            self.package,
        )
        self.default_backend_names = default_backend_names
        self.harness = harness
        self._memo: dict[tuple, frozenset[str]] = {}

    def _is_backend(self, expr: ast.AST, names: set[str]) -> bool:
        if isinstance(expr, ast.Await):
            expr = expr.value
        if isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name):
            return expr.func.id == "_backend"
        if isinstance(expr, ast.Name):
            return expr.id in names
        if isinstance(expr, ast.Attribute):
            return self.attr_backend and expr.attr == "backend" and isinstance(expr.value, ast.Name)
        return False

    @staticmethod
    def _headless(expr: ast.AST) -> bool:
        if isinstance(expr, ast.Await):
            expr = expr.value
        if not isinstance(expr, ast.Call):
            return False
        func = expr.func
        name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
        return name == "EzdxfBackend"

    def _backend_names(self, fn: ast.AST, bound: frozenset[str]) -> set[str]:
        headless = {
            target.id
            for node in ast.walk(fn)
            if isinstance(node, ast.Assign) and self._headless(node.value)
            for target in node.targets
            if isinstance(target, ast.Name)
        }
        names = (set(self.default_backend_names) | set(bound)) - headless
        for _ in range(3):
            for node in ast.walk(fn):
                if isinstance(node, ast.Assign) and self._is_backend(node.value, names):
                    names |= {t.id for t in node.targets if isinstance(t, ast.Name)}
                elif isinstance(node, ast.AnnAssign) and node.value is not None:
                    if isinstance(node.target, ast.Name) and self._is_backend(node.value, names):
                        names.add(node.target.id)
            names -= headless
        return names

    @staticmethod
    def _bind(callee: ast.AST, call: ast.Call, roles: dict[int | str, str]) -> dict[str, str]:
        """Callee parameter name -> role, for the call arguments that carry one."""
        args = callee.args
        positional = [a.arg for a in (*args.posonlyargs, *args.args)]
        out: dict[str, str] = {}
        for key, role in roles.items():
            if isinstance(key, int):
                if key < len(positional):
                    out[positional[key]] = role
            else:
                out[key] = role
        return out

    def entries(
        self,
        fn: ast.AST,
        bound: frozenset[str] = frozenset(),
        ctx: frozenset[str] = frozenset(),
        stack: tuple[str, ...] = (),
    ) -> frozenset[str]:
        key = (getattr(fn, "name", id(fn)), bound, ctx)
        if key in self._memo:
            return self._memo[key]
        self._memo[key] = frozenset()  # recursion guard
        names = self._backend_names(fn, bound)
        ctx_names = set(ctx)
        if isinstance(fn, _FUNCS):
            ctx_names |= {a.arg for a in fn.args.args + fn.args.kwonlyargs if a.arg == "ctx"}
        harness_names = set(_HARNESS_NAMES)
        if isinstance(fn, _FUNCS):
            for a in (*fn.args.args, *fn.args.kwonlyargs):
                if a.annotation is not None and "LiveHarness" in ast.unparse(a.annotation):
                    harness_names.add(a.arg)
        imports = {**self.top_imports, **_imports(ast.walk(fn), self.package)}
        found: set[str] = set()
        for node in ast.walk(fn):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if isinstance(func, ast.Attribute) and self._is_backend(func.value, names):
                found.add(f"backend.{func.attr}")
                continue
            if (
                self.harness is not None
                and isinstance(func, ast.Attribute)
                and isinstance(func.value, ast.Name)
                and func.value.id in harness_names
                and func.attr in self.harness.methods
            ):
                found |= self.harness.method_entries(func.attr)
                continue
            roles: dict[int | str, str] = {}
            for index, arg in enumerate(node.args):
                if self._is_backend(arg, names):
                    roles[index] = "backend"
                elif isinstance(arg, ast.Name) and arg.id in ctx_names:
                    roles[index] = "ctx"
            for keyword in node.keywords:
                if keyword.arg is None:
                    continue
                if self._is_backend(keyword.value, names):
                    roles[keyword.arg] = "backend"
                elif isinstance(keyword.value, ast.Name) and keyword.value.id in ctx_names:
                    roles[keyword.arg] = "ctx"
            if not roles:
                continue
            local = func.id if isinstance(func, ast.Name) else None
            if local is not None and local in self.functions and local not in imports:
                callee = self.functions[local]
                if local in stack:
                    continue
                binding = self._bind(callee, node, roles)
                found |= self.entries(
                    callee,
                    frozenset(p for p, r in binding.items() if r == "backend"),
                    frozenset(p for p, r in binding.items() if r == "ctx"),
                    (*stack, local),
                )
                continue
            if "backend" not in roles.values():
                continue
            target = None
            if isinstance(func, ast.Name) and func.id in imports:
                kind, qualified = imports[func.id]
                target = qualified if kind == "func" else None
            elif (
                isinstance(func, ast.Attribute)
                and isinstance(func.value, ast.Name)
                and imports.get(func.value.id, ("", ""))[0] == "module"
            ):
                target = _qualify(imports[func.value.id][1], func.attr)
            if target is not None:
                found.add(target)
        result = frozenset(found)
        self._memo[key] = result
        return result


class _Harness(_Module):
    """``LiveHarness``: each method's backend calls, through ``self.<method>()``."""

    def __init__(self) -> None:
        super().__init__(HARNESS_PATH, default_backend_names=frozenset())
        cls = next(
            n for n in self.tree.body if isinstance(n, ast.ClassDef) and n.name == "LiveHarness"
        )
        self.methods = {n.name: n for n in cls.body if isinstance(n, _FUNCS)}
        self._method_memo: dict[str, frozenset[str]] = {}

    def method_entries(self, name: str, stack: tuple[str, ...] = ()) -> frozenset[str]:
        if name in self._method_memo:
            return self._method_memo[name]
        self._method_memo[name] = frozenset()
        method = self.methods[name]
        found = set(self.entries(method))
        for node in ast.walk(method):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "self"
                and node.func.attr in self.methods
                and node.func.attr not in (*stack, name)
            ):
                found |= self.method_entries(node.func.attr, (*stack, name))
        result = frozenset(found)
        self._method_memo[name] = result
        return result


# ── the two maps ────────────────────────────────────────────────────────────


def _decorator_name(node: ast.AST) -> str:
    return ast.unparse(node.func if isinstance(node, ast.Call) else node)


def _tool_functions() -> dict[str, ast.AST]:
    tree = _parse(SERVER_PATH)
    return {
        node.name: node
        for node in tree.body
        if isinstance(node, _FUNCS)
        and any(_decorator_name(d) == "mcp.tool" for d in node.decorator_list)
    }


def tool_costs() -> dict[str, str | None]:
    """Each tool's ``@cad_tool(cost=...)``, read from server.py."""
    costs: dict[str, str | None] = {}
    for name, node in _tool_functions().items():
        cost = None
        for decorator in node.decorator_list:
            if isinstance(decorator, ast.Call) and _decorator_name(decorator) == "cad_tool":
                for keyword in decorator.keywords:
                    if keyword.arg == "cost" and isinstance(keyword.value, ast.Constant):
                        cost = keyword.value.value
        costs[name] = cost
    return costs


def tool_entry_points() -> dict[str, set[str]]:
    """Registered tool -> its entry points (generic reads dropped for writers)."""
    server = _Module(SERVER_PATH, default_backend_names=frozenset(), attr_backend=False)
    costs = tool_costs()
    out: dict[str, set[str]] = {}
    for name, node in _tool_functions().items():
        entries = set(server.entries(node, stack=(name,)))
        if costs.get(name) != "read":
            entries -= GENERIC_READS
        out[name] = entries
    return out


def _smoke_entries(path: Path, harness: _Harness) -> set[str]:
    module = _Module(path, default_backend_names=frozenset({"backend"}), harness=harness)
    found: set[str] = set()
    for node in module.tree.body:
        if isinstance(node, _FUNCS):
            found |= module.entries(node, stack=(node.name,))
        elif isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, _FUNCS):
                    found |= module.entries(item, stack=(item.name,))
    return found


def smoke_entry_points(matrix: dict[str, Any]) -> dict[str, set[str]]:
    """Smoke name (as the matrix names it) -> the entry points its script reaches."""
    harness = _Harness()
    out: dict[str, set[str]] = {}
    for smoke, row in newest_rows(matrix).items():
        path = ROOT / row["script"]
        out[smoke] = _smoke_entries(path, harness) if path.is_file() else set()
    return out


# ── the matrix ──────────────────────────────────────────────────────────────


def newest_matrix() -> Path:
    """The live matrix that ended last (``benchmarks/results/live/<release>/matrix.json``)."""
    found = sorted(LIVE_DIR.glob("*/matrix.json"))
    if not found:
        raise FileNotFoundError(f"no live matrix under {LIVE_DIR}")

    def ended(path: Path) -> tuple[str, str]:
        data = json.loads(path.read_text(encoding="utf-8"))
        return (str(data.get("ended_at") or ""), path.as_posix())

    return max(found, key=ended)


def newest_rows(matrix: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Each smoke's newest row (by ``ended_at``, the later row winning a tie)."""
    rows: dict[str, dict[str, Any]] = {}
    for row in matrix.get("rows") or []:
        held = rows.get(row["smoke"])
        if held is None or str(row.get("ended_at") or "") >= str(held.get("ended_at") or ""):
            rows[row["smoke"]] = row
    return rows


# ── the join ────────────────────────────────────────────────────────────────


def classify(entries: set[str], smoke_map: dict[str, set[str]], rows: dict[str, dict]) -> dict:
    passing = [s for s, r in rows.items() if r.get("status") == "pass"]
    failing = [s for s, r in rows.items() if r.get("status") == "fail"]
    passed = {e for e in entries if any(e in smoke_map.get(s, ()) for s in passing)}
    failed = {e for e in entries if any(e in smoke_map.get(s, ()) for s in failing)}
    if entries and passed == entries:
        live = "pass"
    elif passed:
        live = "partial"
    elif failed:
        live = "fail"
    else:
        live = "unmeasured"
    smokes = sorted(s for s in (*passing, *failing) if entries & smoke_map.get(s, set()))
    return {"live": live, "smokes": smokes}


def build() -> dict[str, Any]:
    matrix_path = newest_matrix()
    matrix = json.loads(matrix_path.read_text(encoding="utf-8"))
    rows = newest_rows(matrix)
    smoke_map = smoke_entry_points(matrix)
    tools = {
        name: classify(entries, smoke_map, rows)
        for name, entries in sorted(tool_entry_points().items())
    }
    return {
        "_comment": (
            "GENERATED FILE - do not edit by hand. Tools joined with the live smoke "
            f"matrix by AST; regenerate with `{REGENERATE_COMMAND}`."
        ),
        "matrix": matrix_path.relative_to(ROOT).as_posix(),
        "release": matrix.get("release"),
        "seat": matrix.get("seat"),
        "server_sha": (matrix.get("server") or {}).get("sha"),
        "tools": tools,
    }


def render(data: dict[str, Any]) -> str:
    return json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Join the tools with the live smoke matrix.")
    parser.add_argument("--check", action="store_true", help="exit 1 if the committed file drifted")
    args = parser.parse_args(argv)
    text = render(build())
    if args.check:
        current = EVIDENCE_PATH.read_text(encoding="utf-8") if EVIDENCE_PATH.exists() else None
        if current == text:
            print(f"ok: {EVIDENCE_REL_PATH} matches the tools and the live matrix")
            return 0
        reason = "is missing" if current is None else "has drifted"
        print(f"DRIFT: {EVIDENCE_REL_PATH} {reason}")
        print(f"       regenerate it with: {REGENERATE_COMMAND}")
        return 1
    EVIDENCE_PATH.write_text(text, encoding="utf-8", newline="\n")
    counts: dict[str, int] = {}
    for row in json.loads(text)["tools"].values():
        counts[row["live"]] = counts.get(row["live"], 0) + 1
    print(
        f"wrote {EVIDENCE_REL_PATH}: " + ", ".join(f"{k} {counts.get(k, 0)}" for k in LIVE_STATES)
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
