# -*- coding: utf-8 -*-
"""import_graph_audit — 母仓 import 图谱断链审计（P5 防复发哨兵）

背景：母子仓迁移采用"选择性拷贝"，曾积累 97 个断链模块（母仓代码 import 了仓内
不存在的模块），全靠临床报错发现。本工具把该病灶纳入治理：静态 AST 扫描全仓本地
import，输出断链清单，与基线比对只报**增量**（存量递减原则）。

用法:
    python scripts/diag/import_graph_audit.py                 # 扫描并与基线比对
    python scripts/diag/import_graph_audit.py --write-baseline  # 重生成基线（清偿存量后）
    python scripts/diag/import_graph_audit.py --json            # 机器可读输出

判读:
    exit 0 = 无新增断链；exit 1 = 发现新增断链（当轮报警，勿拖到运行期）
挂载: scripts/governance/_health_parts/_checks.py::check_import_graph（B4 full 模式）
"""
from __future__ import annotations

import argparse
import ast
import json
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent.parent
BASELINE = BASE / "config" / "import_graph_baseline.json"
SUB_REPO = Path(r"<业务仓>")  # 私拷对照源（本机存在才启用 SUB-HAS 标注）

LOCAL_HEADS = {
    "scripts", "utils", "services", "siqqis_core", "api_gateway", "config", "database",
    "core", "daemon", "agents", "king_console", "auth", "events", "models",
    "schemas", "contracts", "observability", "tools", "sdk", "human_review",
}
SKIP_PARTS = ("__pycache__", ".git", "node_modules", "_archive", "_hot_data",
              "output", "logs", "deploy", "docs", "OneTakeMVP", "human_review" + chr(92) + "web_ui")
# 排除扫描根的目录（顶层）
# 2026-10-20 治理低分修复 W4.1：12 条「新增断链」全部来自 third_party/**/source-snapshots/**
# （竞品源码快照 agiresearch-siqqis_core / jennyzzt-dgm）。它们的顶层包名恰好也叫 siqqis_core、utils，
# 与母仓 LOCAL_HEADS 撞名，靠包名判「本地 import」分不开——只能按扫描根剪枝。
# data/ 与 body-context-isolation/ 是运行时产物根与母仓隔离副本，tmp/ 是临时区，
# 同属「不是母仓运行模块」（与 capability_scanner.SKIP_ROOT_DIRS 同口径）。
TOP_SKIP = {".git", "_hot_data", "output", "logs", "node_modules", "deploy",
            "scripts" + chr(92) + "_product_ops_archive",
            "third_party", "body-context-isolation", "data", "tmp"}


def _resolve_mother(mod: str) -> bool:
    parts = mod.split(".")
    for base in (BASE, BASE / "siqqis_core" / "src"):
        p = base.joinpath(*parts)
        if p.with_suffix(".py").exists() or p.is_dir():
            return True
    return False


def _in_sub(mod: str) -> bool:
    if not SUB_REPO.is_dir():
        return False
    parts = mod.split(".")
    p = SUB_REPO.joinpath(*parts)
    return p.with_suffix(".py").exists() or p.is_dir()


def _local_imports(tree: ast.AST):
    """返回 (module, is_top_level) 列表。"""
    out = []

    def walk(node, depth):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.Import):
                out.extend((a.name, depth == 0) for a in child.names)
            elif isinstance(child, ast.ImportFrom):
                if child.level == 0 and child.module:
                    out.append((child.module, depth == 0))
                # 相对 import(level>0) 是包内寻址，无文件上下文无法解绝对地址 → 跳过防误报
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                walk(child, depth + 1)
            else:
                walk(child, depth)

    walk(tree, 0)
    return out


def scan_broken():
    """全仓扫描。返回 {module: {"refs": int, "top_level": bool, "sub_has": bool, "files": [...]}}"""
    broken = {}
    for dp, dn, fn in os_walk():
        for f in fn:
            if not f.endswith(".py"):
                continue
            p = Path(dp) / f
            try:
                tree = ast.parse(p.read_text(encoding="utf-8", errors="ignore"))
            except Exception:
                continue
            rel = str(p.relative_to(BASE))
            for mod, top in _local_imports(tree):
                head = mod.split(".")[0]
                if head not in LOCAL_HEADS:
                    continue
                if _resolve_mother(mod):
                    continue
                rec = broken.setdefault(mod, {"refs": 0, "top_level": False, "sub_has": None, "files": []})
                rec["refs"] += 1
                rec["top_level"] = rec["top_level"] or top
                if rec["sub_has"] is None:
                    rec["sub_has"] = _in_sub(mod)
                if len(rec["files"]) < 3:
                    rec["files"].append(rel)
    return broken


def os_walk():
    for dp, dn, fn in os__walk(str(BASE)):
        rel = os_relpath(dp)
        if any(s in rel for s in SKIP_PARTS):
            dn[:] = []
            continue
        # 顶层剪枝
        top = rel.split(os_sep)[0] if rel != "." else ""
        dn[:] = [d for d in dn if not (rel == "." and os_join(top, d) in TOP_SKIP)]
        yield dp, dn, fn


import os as _os

os_sep = _os.sep


def os__walk(root):
    return _os.walk(root)


def os_relpath(p):
    return _os.path.relpath(p, str(BASE))


def os_join(a, b):
    return _os.path.join(a, b)


def load_baseline():
    if BASELINE.exists():
        try:
            return set(json.loads(BASELINE.read_text(encoding="utf-8")).get("broken", []))
        except Exception:
            return set()
    return set()


def main():
    ap = argparse.ArgumentParser(description="import graph broken-link audit")
    ap.add_argument("--write-baseline", action="store_true", help="以当前扫描结果重建基线")
    ap.add_argument("--json", action="store_true", help="JSON 输出")
    args = ap.parse_args()

    broken = scan_broken()
    names = sorted(broken)

    if args.write_baseline:
        BASELINE.parent.mkdir(parents=True, exist_ok=True)
        BASELINE.write_text(json.dumps({
            "_manifest": "import 断链基线（import_graph_audit.py --write-baseline 生成）。治理目标=存量递减至 []；新增断链=B4 check_import_graph 报 warn。",
            "generated": _os.environ.get("SIQQIS_AUDIT_STAMP", _os.path.basename(__file__)),
            "broken": names,
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"baseline written: {len(names)} broken modules -> {BASELINE.relative_to(BASE)}")
        return 0

    old = load_baseline()
    new = [n for n in names if n not in old]
    fixed = [n for n in sorted(old) if n not in names]
    result = {
        "scanned_broken": len(names),
        "baseline_size": len(old),
        "new_broken": {n: broken[n] for n in new},
        "since_baseline_fixed": fixed,
    }
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"broken now={len(names)} baseline={len(old)} NEW={len(new)} fixed={len(fixed)}")
        for n in new:
            rec = broken[n]
            print(f"  NEW [{ 'TOP' if rec['top_level'] else 'lazy'}|{'SUB' if rec['sub_has'] else 'BOTH-MISS'}] {n} <- {rec['files']}")
    return 1 if new else 0


if __name__ == "__main__":
    sys.exit(main())
