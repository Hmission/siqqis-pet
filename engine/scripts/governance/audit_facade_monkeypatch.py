# D-FORMAT:v1
"""
门面 monkeypatch 审计：扫描 tests/ 下 monkeypatch.setattr，对照门面→impl 映射，
标记「目标为门面模块」的 patch，并给出建议 patch 的实现体模块路径。

用法:
  python scripts/governance/audit_facade_monkeypatch.py
  python scripts/governance/audit_facade_monkeypatch.py --json output/facade_monkeypatch_audit.json
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.governance.facade_delegation import list_facade_impl_pairs  # noqa: E402

TESTS_ROOT = PROJECT_ROOT / "tests"
DEFAULT_OUT = PROJECT_ROOT / "output" / "facade_monkeypatch_audit.json"


def _facade_module_map() -> Dict[str, str]:
    """facade 完整模块路径 -> implementation 完整模块路径（无 .py 后缀）。"""
    fac_to_impl: Dict[str, str] = {}
    for fac_fp, impl_fp in list_facade_impl_pairs(PROJECT_ROOT):
        fac_mod = fac_fp.replace("/", ".")[: -len(".py")]
        impl_mod = impl_fp.replace("/", ".")[: -len(".py")]
        fac_to_impl[fac_mod] = impl_mod
    return fac_to_impl


def _resolve_imports(tree: ast.AST) -> Dict[str, str]:
    """简单映射：本地名 -> 完整模块路径（仅模块级 import）。"""
    m: Dict[str, str] = {}
    for node in getattr(tree, "body", []):
        if isinstance(node, ast.Import):
            for a in node.names:
                mod = a.name
                local = a.asname or mod.split(".")[-1]
                m[local] = mod
        elif isinstance(node, ast.ImportFrom) and node.module:
            for a in node.names:
                if a.name == "*":
                    continue
                local = a.asname or a.name
                m[local] = f"{node.module}.{a.name}"
    return m


def _target_to_module_str(
    node: ast.AST,
    imports: Dict[str, str],
) -> Optional[str]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        bound = imports.get(node.id)
        return bound
    if isinstance(node, ast.Attribute):
        base = node.value
        if isinstance(base, ast.Name):
            prefix = imports.get(base.id)
            if prefix:
                return f"{prefix}.{node.attr}"
        # 常见: import api.dispatch_endpoints as dep — 已由 Name 处理
    return None


class _MonkeypatchVisitor(ast.NodeVisitor):
    def __init__(self, imports: Dict[str, str], fac_map: Dict[str, str]):
        self.imports = imports
        self.fac_map = fac_map
        self.rows: List[Dict[str, Any]] = []

    def visit_Call(self, node: ast.Call) -> None:
        if isinstance(node.func, ast.Attribute) and node.func.attr == "setattr":
            if isinstance(node.func.value, ast.Name) and node.func.value.id == "monkeypatch":
                if len(node.args) >= 2:
                    mod_s = _target_to_module_str(node.args[0], self.imports)
                    attr_node = node.args[1]
                    attr = None
                    if isinstance(attr_node, ast.Constant) and isinstance(attr_node.value, str):
                        attr = attr_node.value
                    elif isinstance(attr_node, ast.Name):
                        attr = attr_node.id
                    lineno = getattr(node, "lineno", 0)
                    self._record(mod_s, attr, lineno)
        self.generic_visit(node)

    def _record(self, mod_s: Optional[str], attr: Optional[str], lineno: int) -> None:
        if not mod_s or mod_s not in self.fac_map:
            return
        impl = self.fac_map[mod_s]
        self.rows.append(
            {
                "target_module": mod_s,
                "attr": attr,
                "line": lineno,
                "is_facade_target": True,
                "suggested_impl_module": impl,
                "hint": "若 patch 未生效，改为对 implementation 模块 setattr 或确保调用经门面绑定对象",
            }
        )


def scan_tests() -> Dict[str, Any]:
    fac_map = _facade_module_map()
    by_file: List[Dict[str, Any]] = []
    total = 0
    for path in sorted(TESTS_ROOT.rglob("*.py")):
        if path.name.startswith("__"):
            continue
        try:
            src = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        try:
            tree = ast.parse(src, filename=str(path))
        except SyntaxError:
            continue
        imports = _resolve_imports(tree)
        vis = _MonkeypatchVisitor(imports, fac_map)
        vis.visit(tree)
        if vis.rows:
            rel = str(path.relative_to(PROJECT_ROOT)).replace("\\", "/")
            total += len(vis.rows)
            by_file.append({"file": rel, "findings": vis.rows})
    return {
        "facade_modules": sorted(fac_map.keys()),
        "files_with_facade_monkeypatch": len(by_file),
        "finding_count": total,
        "by_file": by_file,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", type=str, default=str(DEFAULT_OUT), help="报告输出路径")
    args = ap.parse_args()
    report = scan_tests()
    out = Path(args.json)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"[OK] 门面相关 monkeypatch 命中 {report['finding_count']} 处，"
        f"{report['files_with_facade_monkeypatch']} 个文件 -> {out.relative_to(PROJECT_ROOT)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
