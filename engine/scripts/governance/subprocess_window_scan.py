# -*- coding: utf-8 -*-
"""AST guard for console subprocesses spawned by SIQQIS_CORE background services."""

from __future__ import annotations

import argparse
import ast
import json
import sys
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCAN_TARGETS = (
    "services",
    "siqqis_core/src/siqqis_core",
    "king_agent_daemon.py",
    "king_console",
    "daemon",
    "scripts/guardian",
    "scripts/agent/memory_bus_impl/_body.py",
    "scripts/agent/agent_router_perception.py",
)
FOREGROUND_EXCLUDED_DIRS = {"scripts", "tests", "__pycache__"}
SUBPROCESS_METHODS = {"run", "Popen", "call", "check_output", "check_call"}
ASYNC_METHODS = {"create_subprocess_exec", "create_subprocess_shell"}


@dataclass(frozen=True)
class Finding:
    file: str
    line: int
    call: str
    reason: str


def _call_name(node: ast.Call, aliases: dict[str, str]) -> str | None:
    func = node.func
    if isinstance(func, ast.Attribute):
        owner = aliases.get(func.value.id, func.value.id) if isinstance(func.value, ast.Name) else ""
        if owner == "subprocess" and func.attr in SUBPROCESS_METHODS:
            return f"subprocess.{func.attr}"
        if owner == "asyncio" and func.attr in ASYNC_METHODS:
            return f"asyncio.{func.attr}"
    if isinstance(func, ast.Name):
        resolved = aliases.get(func.id, "")
        if resolved in {f"subprocess.{name}" for name in SUBPROCESS_METHODS}:
            return resolved
        if resolved in {f"asyncio.{name}" for name in ASYNC_METHODS}:
            return resolved
    return None


def _import_aliases(tree: ast.AST) -> dict[str, str]:
    aliases: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for item in node.names:
                if item.name in {"subprocess", "asyncio"}:
                    aliases[item.asname or item.name] = item.name
        elif isinstance(node, ast.ImportFrom) and node.module in {"subprocess", "asyncio"}:
            for item in node.names:
                aliases[item.asname or item.name] = f"{node.module}.{item.name}"
    return aliases


def _safe_flag_names(tree: ast.AST, aliases: dict[str, str]) -> set[str]:
    names: set[str] = set()
    assignments = [node for node in ast.walk(tree) if isinstance(node, (ast.Assign, ast.AnnAssign))]
    changed = True
    while changed:
        changed = False
        for node in assignments:
            if not _has_no_window(node.value, names, aliases):
                continue
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if isinstance(target, ast.Name) and target.id not in names:
                    names.add(target.id)
                    changed = True
    return names


def _has_no_window(
    node: ast.AST | None,
    safe_names: set[str] | None = None,
    aliases: dict[str, str] | None = None,
) -> bool:
    if node is None:
        return False
    aliases = aliases or {}
    if isinstance(node, ast.Constant):
        return node.value == 0x08000000
    if isinstance(node, ast.Name):
        return node.id in (safe_names or set())
    if isinstance(node, ast.Attribute):
        owner = aliases.get(node.value.id, node.value.id) if isinstance(node.value, ast.Name) else ""
        return node.attr == "CREATE_NO_WINDOW" and owner == "subprocess"
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "getattr":
        if len(node.args) < 2 or not isinstance(node.args[0], ast.Name):
            return False
        owner = aliases.get(node.args[0].id, node.args[0].id)
        return owner == "subprocess" and isinstance(node.args[1], ast.Constant) and node.args[1].value == "CREATE_NO_WINDOW"
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return _has_no_window(node.left, safe_names, aliases) or _has_no_window(node.right, safe_names, aliases)
    if isinstance(node, ast.IfExp):
        return (
            _has_no_window(node.body, safe_names, aliases)
            and _has_no_window(node.orelse, safe_names, aliases)
        ) or (
            isinstance(node.body, ast.Constant) and node.body.value == 0
            and _has_no_window(node.orelse, safe_names, aliases)
        ) or (
            isinstance(node.orelse, ast.Constant) and node.orelse.value == 0
            and _has_no_window(node.body, safe_names, aliases)
        )
    return False


def _function_for(node: ast.AST, parents: dict[ast.AST, ast.AST]) -> ast.AST | None:
    current = node
    while current in parents:
        current = parents[current]
        if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return current
    return None


def _safe_kwargs(
    function: ast.AST | None,
    keyword: str | None,
    safe_names: set[str] | None = None,
    aliases: dict[str, str] | None = None,
) -> bool:
    if function is None:
        return False
    aliases = aliases or {}
    local_safe = set(safe_names or ())
    assignments = [node for node in ast.walk(function) if isinstance(node, ast.Assign)]
    changed = True
    while changed:
        changed = False
        for node in assignments:
            if not _has_no_window(node.value, local_safe, aliases):
                continue
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id not in local_safe:
                    local_safe.add(target.id)
                    changed = True
    for node in assignments:
        if keyword is None:
            continue
        if any(isinstance(target, ast.Subscript) and isinstance(target.value, ast.Name)
               and target.value.id == "kwargs" and isinstance(target.slice, ast.Constant)
               and target.slice.value == keyword and _has_no_window(node.value, local_safe, aliases)
               for target in node.targets):
            return True
    return False


def scan_source(source: str, filename: str) -> tuple[list[Finding], int]:
    try:
        tree = ast.parse(source, filename=filename)
    except SyntaxError as exc:
        return [Finding(filename, exc.lineno or 0, "parse", f"SyntaxError: {exc.msg}")], 1
    aliases = _import_aliases(tree)
    safe_names = _safe_flag_names(tree, aliases)
    parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
    findings: list[Finding] = []
    calls = 0
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        call_name = _call_name(node, aliases)
        if call_name is None:
            continue
        calls += 1
        function = _function_for(node, parents)
        direct = next((kw.value for kw in node.keywords if kw.arg == "creationflags"), None)
        if _has_no_window(direct, safe_names, aliases):
            continue
        if any(kw.arg is None for kw in node.keywords) and _safe_kwargs(function, "creationflags", safe_names, aliases):
            continue
        reason = "creationflags=0 does not include CREATE_NO_WINDOW" if direct is not None else "missing creationflags=CREATE_NO_WINDOW"
        findings.append(Finding(filename, node.lineno, call_name, reason))
    return findings, calls


def _scan_file(path: Path) -> tuple[list[Finding], int]:
    return scan_source(path.read_text(encoding="utf-8-sig"), path.as_posix())


def _background_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for target in SCAN_TARGETS:
        path = root / target
        if not path.exists():
            raise FileNotFoundError(target)
        if path.is_file():
            files.append(path)
            continue
        for file in path.rglob("*.py"):
            relative_parts = file.relative_to(path).parts
            if path == root / "siqqis_core/src/siqqis_core" and any(part in FOREGROUND_EXCLUDED_DIRS for part in relative_parts):
                continue
            files.append(file)
    return sorted(set(files))


def scan_repository(root: Path = REPO_ROOT) -> dict:
    input_errors: list[str] = []
    try:
        files = _background_files(root)
    except FileNotFoundError as exc:
        return {"status": "INPUT_BAD", "exit_code": 2, "input_errors": [f"missing scan target: {exc}"], "findings": []}
    findings: list[Finding] = []
    calls = 0
    for file in files:
        try:
            file_findings, file_calls = _scan_file(file)
        except (OSError, UnicodeError) as exc:
            input_errors.append(f"{file.relative_to(root).as_posix()}: {exc}")
            continue
        calls += file_calls
        for finding in file_findings:
            if finding.call == "parse":
                input_errors.append(f"{finding.file}:{finding.line}: {finding.reason}")
            else:
                findings.append(finding)
    exit_code = 2 if input_errors else 1 if findings else 0
    return {
        "status": {0: "PASS", 1: "FAIL", 2: "INPUT_BAD"}[exit_code],
        "exit_code": exit_code,
        "root": str(root),
        "scan_targets": list(SCAN_TARGETS),
        "excluded_foreground_dirs": sorted(FOREGROUND_EXCLUDED_DIRS),
        "files_scanned": len(files),
        "subprocess_calls_scanned": calls,
        "violation_count": len(findings),
        "input_errors": input_errors,
        "findings": [asdict(item) for item in findings],
    }


def self_test() -> dict:
    cases = {
        "missing": ("import subprocess\nsubprocess.run(['tool'])\n", 1),
        "zero": ("import subprocess\nsubprocess.run(['tool'], creationflags=0)\n", 1),
        "flagged": ("import subprocess\nsubprocess.run(['tool'], creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))\n", 0),
        "async_flagged": ("import asyncio, subprocess\nasyncio.create_subprocess_exec('tool', creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))\n", 0),
        "alias_safe": ("import subprocess\n_NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)\nsubprocess.run(['tool'], creationflags=_NO_WINDOW)\n", 0),
        "alias_missing": ("from subprocess import Popen as launch\nlaunch(['tool'])\n", 1),
        "kwargs_flagged": ("import subprocess\ndef launch():\n    kwargs = {}\n    kwargs['creationflags'] = subprocess.CREATE_NO_WINDOW\n    subprocess.Popen(['tool'], **kwargs)\n", 0),
        "literal_flagged": ("import subprocess\nsubprocess.run(['tool'], creationflags=0x08000000)\n", 0),
        "string_is_not_flag": ("import subprocess\nsubprocess.run(['tool'], creationflags='CREATE_NO_WINDOW')\n", 1),
        "masked_flag": ("import subprocess\nsubprocess.run(['tool'], creationflags=subprocess.CREATE_NO_WINDOW & 0)\n", 1),
    }
    results = {}
    with tempfile.TemporaryDirectory(prefix="siqqis_core-window-scan-") as temp:
        for name, (source, expected) in cases.items():
            path = Path(temp) / f"{name}.py"
            path.write_text(source, encoding="utf-8")
            findings, calls = _scan_file(path)
            actual = len(findings)
            results[name] = {"expected_violations": expected, "actual_violations": actual, "calls": calls,
                             "pass": actual == expected and calls == 1}
        broken_root = Path(temp) / "broken"
        broken_root.mkdir()
        input_result = scan_repository(broken_root)
        results["missing_scan_surface"] = {"expected_exit_code": 2, "actual_exit_code": input_result["exit_code"],
                                            "pass": input_result["exit_code"] == 2}
    return {"pass": all(item["pass"] for item in results.values()), "cases": results}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=REPO_ROOT)
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = self_test() if args.self_test else scan_repository(args.root.resolve())
    exit_code = int(result["exit_code"]) if not args.self_test else (0 if result["pass"] else 1)
    rendered = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        args.output.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
